"""Plain-language helpers for the simple 18-karat gold screen.

They turn the output of the existing signal/backtest engine into:

* short action labels («بخر»، «بفروش»، «نگه دار»),
* one short Persian sentence built from the recent real prices,
* a simple buy/sell history list with prices and profit/loss.

No number is invented here: prices and percentages come from the stored
TGJU candles and the existing signal and backtest engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .indicators import detect_trend
from .models import Candle, SignalResult, Vote
from .textfmt import fa_number, fa_pct

SIMPLE_ACTION_FA = {"BUY": "بخر", "SELL": "بفروش", "HOLD": "نگه دار"}
HISTORY_LABEL_FA = {"BUY": "بخر", "SELL": "بفروش", "OPEN": "هنوز نفروخته"}


@dataclass
class HistoryRow:
    """One simple row of the signal history list (prices are rials per gram)."""

    kind: str  # "BUY" | "SELL" | "OPEN"
    date: str
    price: float
    pnl_pct: Optional[float] = None
    label_fa: str = ""


def signal_hint_fa(action: str, candles: Sequence[Candle]) -> str:
    """One short, simple Persian sentence about the current price situation.

    It only uses real stored prices: the 20-day trend direction and whether
    the price is near its 60-day high or low. It never mentions indicators.
    """
    rows = [c for c in candles if c.close > 0]
    if len(rows) < 20:
        return {
            "BUY": "قیمت پایین آمده و زمان خرید است.",
            "SELL": "قیمت بالا رفته و زمان فروش است.",
        }.get(action, "هنوز داده کافی نیست؛ فعلاً دست نگه دار.")

    closes = [c.close for c in rows]
    price = closes[-1]
    trend = detect_trend(closes, 20)
    direction = trend.direction if trend is not None else "side"

    recent = rows[-60:]
    high = max(c.high if c.high > 0 else c.close for c in recent)
    low = min(c.low if c.low > 0 else c.close for c in recent)
    near_high = high > low and (high - price) / high <= 0.02
    near_low = high > low and price > 0 and (price - low) / price <= 0.02

    if action == "BUY":
        if near_low:
            return "قیمت به کمترین قیمت سه ماه اخیر رسیده؛ زمان خرید است."
        if direction == "down":
            return "قیمت پایین آمده و به محدوده خرید رسیده است."
        if direction == "up":
            return "قیمت دوباره رو به بالا آمده؛ زمان خرید است."
        return "قیمت در محدوده مناسب خرید قرار دارد."

    if action == "SELL":
        if near_high:
            return "قیمت به بیشترین قیمت سه ماه اخیر رسیده؛ بهتر است بفروشی."
        if direction == "down":
            return "قیمت از سقف برگشته و رو به پایین است."
        if direction == "up":
            return "قیمت بالا رفته و احتمال برگشت دارد؛ بهتر است بفروشی."
        return "قیمت در محدوده مناسب فروش قرار دارد."

    if direction == "down":
        return "قیمت آرام رو به پایین است؛ فعلاً دست نگه دار."
    if direction == "up":
        return "قیمت آرام رو به بالاست؛ فعلاً دست نگه دار."
    return "قیمت در این محدوده نوسان می‌کند؛ فعلاً دست نگه دار."


def _abs_pct(value: float, decimals: int = 1) -> str:
    """Positive percent without a sign (the direction is written in words)."""
    return fa_pct(abs(float(value)), decimals, signed=False)


def _short_reason_fa(vote: Vote, price: float) -> str:
    """One short Persian line for one indicator, built from the real numbers
    that the indicator used for its vote (details + score)."""
    d = vote.details or {}
    ind = vote.indicator
    score = vote.score

    if ind == "sma":
        s20, s50 = d.get("sma20"), d.get("sma50")
        if d.get("cross_down"):
            return "تقاطع نزولی میانگین ۲۰روزه با ۵۰روزه در ۳ روز اخیر"
        if d.get("cross_up"):
            return "تقاطع صعودی میانگین ۲۰روزه با ۵۰روزه در ۳ روز اخیر"
        if not s20 or price <= 0:
            return ""
        gap = abs(price / s20 - 1.0) * 100.0
        side = "بالای" if price >= s20 else "زیر"
        if s50:
            rel = "بالای" if s20 >= s50 else "زیر"
            return f"قیمت {_abs_pct(gap)} {side} میانگین ۲۰روزه و آن {rel} میانگین ۵۰روزه (SMA)"
        return f"قیمت {_abs_pct(gap)} {side} میانگین ۲۰روزه (SMA)"

    if ind == "ema":
        e12, e26 = d.get("ema12"), d.get("ema26")
        if not e12 or not e26 or price <= 0:
            return ""
        gap = abs(price / e12 - 1.0) * 100.0
        side = "بالای" if price >= e12 else "زیر"
        rel = "بالای" if e12 >= e26 else "زیر"
        return f"قیمت {_abs_pct(gap)} {side} EMA۱۲ و EMA۱۲ {rel} EMA۲۶"

    if ind == "rsi":
        value = d.get("rsi14")
        if value is None:
            return ""
        if value <= 30:
            zone = "اشباع فروش؛ احتمال بازگشت صعودی"
        elif value < 45:
            zone = "نزدیک اشباع فروش"
        elif value <= 55:
            zone = "ناحیه میانی"
        elif value < 70:
            zone = "نیمه بالایی محدوده"
        else:
            zone = "اشباع خرید؛ ریسک اصلاح قیمت"
        return f"RSI ۱۴روزه {fa_number(value, 1)}: {zone}"

    if ind == "macd":
        hist = d.get("hist")
        if score >= 0.9:
            return "تقاطع صعودی MACD با خط سیگنال در ۳ روز اخیر"
        if score <= -0.9:
            return "تقاطع نزولی MACD با خط سیگنال در ۳ روز اخیر"
        if hist is None:
            return ""
        if hist > 0:
            if score >= 0.7:
                return "MACD بالای خط سیگنال و در حال تقویت مومنتوم صعودی"
            return "MACD بالای خط سیگنال ولی در حال ضعیف شدن"
        if score <= -0.7:
            return "MACD زیر خط سیگنال و در حال تقویت فشار فروش"
        return "MACD زیر خط سیگنال ولی در حال بهبود"

    if ind == "bollinger":
        pct_b = d.get("pct_b")
        if pct_b is None:
            return ""
        pos = f"جایگاه {fa_number(abs(pct_b) * 100.0)}٪ از باند"
        if pct_b < 0:
            return f"قیمت {fa_number(abs(pct_b) * 100.0)}٪ زیر باند پایین بولینگر"
        if pct_b > 1:
            return f"قیمت {fa_number(abs(pct_b) * 100.0)}٪ بالای باند بالای بولینگر"
        if score >= 0.45:
            return f"قیمت نزدیک باند پایین بولینگر ({pos})"
        if score <= -0.45:
            return f"قیمت نزدیک باند بالای بولینگر ({pos})"
        return f"قیمت داخل باندهای بولینگر ({pos})"

    if ind == "stochastic":
        k = d.get("k")
        if k is None:
            return ""
        if score >= 0.9:
            zone = "اشباع فروش با تقاطع صعودی %K و %D"
        elif score >= 0.6:
            zone = "اشباع فروش"
        elif score <= -0.9:
            zone = "اشباع خرید با تقاطع نزولی %K و %D"
        elif score <= -0.6:
            zone = "اشباع خرید"
        elif score > 0:
            zone = "بالای خط %D"
        elif score < 0:
            zone = "زیر خط %D"
        else:
            zone = "خنثی"
        return f"استوکاستیک %K {fa_number(k, 1)}: {zone}"

    if ind == "trend":
        slope = d.get("slope_pct_per_day")
        r2 = d.get("r2")
        if slope is None:
            return ""
        word = {"up": "صعودی", "down": "نزولی"}.get(str(d.get("direction")), "خنثی")
        tail = f" (R² {fa_number(r2, 2)})" if r2 is not None else ""
        return f"روند ۲۰روزه {word} با شیب {_abs_pct(slope)} در روز{tail}"

    if ind == "support_resistance":
        sup, res = d.get("support"), d.get("resistance")
        if d.get("broken_resistance"):
            return "شکستن سطح مقاومت قبلی به سمت بالا"
        if d.get("broken_support"):
            return "شکستن سطح حمایت قبلی به سمت پایین"
        if price <= 0:
            return ""
        if score >= 0.25 and sup:
            return f"قیمت {_abs_pct((price / sup - 1.0) * 100.0)} بالای حمایت {fa_number(sup / 10.0)} تومان"
        if score <= -0.25 and res:
            return f"قیمت {_abs_pct((res / price - 1.0) * 100.0)} زیر مقاومت {fa_number(res / 10.0)} تومان"
        return "قیمت در میانه محدوده حمایت و مقاومت"

    if ind == "volume":
        rel = d.get("relative_volume")
        if rel is None or score == 0:
            return ""
        change = d.get("change_pct") or 0.0
        word = "افزایش" if change >= 0 else "کاهش"
        return f"حجم {fa_number(rel, 2)} برابر میانگین ۲۰روزه همراه با {word} قیمت {_abs_pct(change)}"

    if ind == "nav":
        bubble = d.get("bubble_pct")
        if bubble is None or score == 0:
            return ""
        side = "بالاتر" if bubble >= 0 else "پایین‌تر"
        return f"قیمت {_abs_pct(bubble)} {side} از NAV است"

    return ""


SIGNAL_REASONS_MAX = 3
NEUTRAL_REASON_FA = "همه نشانگرها خنثی هستند؛ دلیلی برای خرید یا فروش نیست."


def signal_reasons_fa(result: Optional[SignalResult], max_factors: int = SIGNAL_REASONS_MAX) -> list[str]:
    """Short Persian reasons behind a signal, from the real votes of the engine.

    Takes the strongest directional indicators (largest |weight * score|) and
    formats each one with the numbers it really used. ATR is not a direction
    factor, so it is never listed. If every indicator is neutral the list has
    one honest line that says so.
    """
    if result is None:
        return ["داده کافی برای تحلیل نشانگرها نیست."]
    votes = list(getattr(result, "votes", None) or [])
    if not votes:
        return ["داده کافی برای تحلیل نشانگرها نیست."]
    price = float(getattr(result, "price", 0.0) or 0.0)
    rank = lambda items: sorted(items, key=lambda v: abs(v.contribution), reverse=True)  # noqa: E731
    ranked = rank(v for v in votes if v.indicator != "atr" and abs(v.score) >= 0.1)
    if not ranked:
        ranked = rank(v for v in votes if v.indicator != "atr" and abs(v.score) > 0)
    out: list[str] = []
    for vote in ranked:
        text = _short_reason_fa(vote, price)
        if text and text not in out:
            out.append(text)
        if len(out) >= max(1, int(max_factors)):
            break
    return out or [NEUTRAL_REASON_FA]


def build_history_rows(result: object, max_trades: int = 8) -> list[HistoryRow]:
    """Build simple buy/sell rows from a backtest result (oldest first).

    Each closed trade becomes a BUY row and a SELL row with its result.
    If the last position is still open, it gets a BUY row and an OPEN row
    with the current profit/loss; it is never shown as a sell.
    """
    if result is None:
        return []
    trades = list(getattr(result, "trades", None) or [])
    if not trades:
        return []
    open_position = bool(getattr(result, "open_position", False))
    if max_trades and max_trades > 0 and len(trades) > max_trades:
        trades = trades[-max_trades:]

    rows: list[HistoryRow] = []
    last_index = len(trades) - 1
    for idx, trade in enumerate(trades):
        rows.append(
            HistoryRow(
                kind="BUY",
                date=trade.entry_date,
                price=trade.entry_price,
                label_fa=HISTORY_LABEL_FA["BUY"],
            )
        )
        is_open = (
            open_position
            and idx == last_index
            and getattr(trade, "exit_reason", "") == "پایان دوره"
        )
        if is_open:
            rows.append(
                HistoryRow(
                    kind="OPEN",
                    date=trade.exit_date,
                    price=trade.exit_price,
                    pnl_pct=trade.pnl_pct,
                    label_fa=HISTORY_LABEL_FA["OPEN"],
                )
            )
        else:
            rows.append(
                HistoryRow(
                    kind="SELL",
                    date=trade.exit_date,
                    price=trade.exit_price,
                    pnl_pct=trade.pnl_pct,
                    label_fa=HISTORY_LABEL_FA["SELL"],
                )
            )
    return rows
