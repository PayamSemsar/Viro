"""Explainable signal engine for gold ETFs.

Every indicator looks at the candles and returns a score in [-1, +1]
(+1 = strong buy, -1 = strong sell, 0 = neutral) plus a Persian reason.
The final score is the weighted average of all scores. The action is:

    score >= buy_threshold   -> BUY  (خرید)
    score <= sell_threshold  -> SELL (فروش)
    otherwise                -> HOLD (نگه دار)

No automatic trading is done here. The output is advice only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence

from .config import (
    DEFAULT_BUY_THRESHOLD,
    DEFAULT_SELL_THRESHOLD,
    DEFAULT_WEIGHTS,
    INDICATOR_KEYS,
    INDICATOR_LABELS_FA,
)
from .indicators import (
    atr,
    bollinger,
    detect_trend,
    ema,
    macd,
    nav_bubble,
    relative_volume,
    rsi,
    sma,
    stochastic,
    support_resistance,
)
from .market_hours import tehran_now
from .models import Candle, Reason, SignalResult, Vote
from .textfmt import fa_digits, fa_number, fa_pct

ACTION_FA = {"BUY": "خرید", "SELL": "فروش", "HOLD": "نگه دار"}
MIN_BARS_WARNING = 30


def _normalize_weights(weights: Optional[dict[str, float]]) -> dict[str, float]:
    """Normalize weights to sum 1. Only the given keys take part; empty falls back to defaults."""
    if not weights:
        merged = dict(DEFAULT_WEIGHTS)
    else:
        merged = {k: 0.0 for k in INDICATOR_KEYS}
        for key in INDICATOR_KEYS:
            if key in weights:
                try:
                    merged[key] = max(0.0, float(weights[key]))
                except (TypeError, ValueError):
                    pass
    total = sum(merged.values())
    if total <= 0:
        return dict(DEFAULT_WEIGHTS)
    return {k: v / total for k, v in merged.items()}


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _sign(value: float, eps: float = 0.10) -> int:
    if value >= eps:
        return 1
    if value <= -eps:
        return -1
    return 0


class SignalEngine:
    """Combines all indicators into one explainable signal."""

    def __init__(
        self,
        weights: Optional[dict[str, float]] = None,
        buy_threshold: float = DEFAULT_BUY_THRESHOLD,
        sell_threshold: float = DEFAULT_SELL_THRESHOLD,
    ) -> None:
        self.weights = _normalize_weights(weights)
        self.buy_threshold = max(0.02, min(0.95, float(buy_threshold)))
        self.sell_threshold = min(-0.02, max(-0.95, float(sell_threshold)))

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def analyze(
        self,
        candles: Sequence[Candle],
        symbol: str = "",
        ins_code: str = "",
        nav: Optional[float] = None,
        market_open: bool = True,
        now: Optional[datetime] = None,
        market_note_fa: str = "",
    ) -> SignalResult:
        as_of = tehran_now(now).isoformat(timespec="seconds")
        bars = list(candles)
        if not bars:
            return SignalResult(
                symbol=symbol,
                ins_code=ins_code,
                action="HOLD",
                action_fa=ACTION_FA["HOLD"],
                score=0.0,
                confidence=0.0,
                price=0.0,
                market_open=market_open,
                as_of=as_of,
                data_date="",
                summary_fa="داده‌ای برای این نماد موجود نیست؛ ابتدا داده را به‌روزرسانی کنید.",
                market_note_fa=market_note_fa,
            )

        closes = [c.close for c in bars]
        highs = [c.high for c in bars]
        lows = [c.low for c in bars]
        volumes = [c.volume for c in bars]
        price = closes[-1]

        evaluators = (
            ("sma", self._eval_sma),
            ("ema", self._eval_ema),
            ("rsi", self._eval_rsi),
            ("macd", self._eval_macd),
            ("bollinger", self._eval_bollinger),
            ("stochastic", self._eval_stochastic),
            ("trend", self._eval_trend),
            ("support_resistance", self._eval_support_resistance),
            ("volume", self._eval_volume),
            ("nav", self._eval_nav),
            ("atr", self._eval_atr),
        )

        context = {
            "closes": closes,
            "highs": highs,
            "lows": lows,
            "volumes": volumes,
            "price": price,
            "nav": nav,
        }

        votes: list[Vote] = []
        extras: dict = {}
        for key, fn in evaluators:
            try:
                score, reason, details, extra = fn(context)
            except Exception as exc:  # never let one indicator break the signal
                score, reason, details, extra = 0.0, f"خطا در محاسبه این نشانگر: {type(exc).__name__}", {}, {}
            extras.update(extra or {})
            score = _clamp(float(score))
            weight = self.weights[key]
            votes.append(
                Vote(
                    indicator=key,
                    label_fa=INDICATOR_LABELS_FA[key],
                    score=score,
                    weight=weight,
                    contribution=weight * score,
                    reason_fa=reason,
                    details=details or {},
                )
            )

        score = _clamp(sum(v.contribution for v in votes))

        if score >= self.buy_threshold:
            action = "BUY"
        elif score <= self.sell_threshold:
            action = "SELL"
        else:
            action = "HOLD"

        buy_votes = sum(1 for v in votes if _sign(v.score) > 0)
        sell_votes = sum(1 for v in votes if _sign(v.score) < 0)
        neutral_votes = len(votes) - buy_votes - sell_votes

        atr_value = extras.get("atr")
        atr_pct = extras.get("atr_pct")
        stop_loss = None
        take_profit = None
        if atr_value and price > 0:
            stop_loss = max(0.0, price - 2.0 * atr_value)
            take_profit = price + 3.0 * atr_value

        confidence = self._confidence(score, action, votes, atr_pct)

        if not market_open:
            action_fa = ACTION_FA["HOLD"] if action == "HOLD" else ACTION_FA[action]
        else:
            action_fa = ACTION_FA[action]

        reasons = [
            Reason(
                indicator=v.indicator,
                label_fa=v.label_fa,
                text_fa=v.reason_fa,
                contribution=v.contribution,
                score=v.score,
            )
            for v in sorted(votes, key=lambda x: abs(x.contribution), reverse=True)
        ]

        summary = self._summary(score, action, confidence, buy_votes, sell_votes, neutral_votes)
        if len(bars) < MIN_BARS_WARNING:
            summary += (
                f" توجه: تنها {fa_digits(len(bars))} روز داده موجود است؛ "
                "برخی نشانگرها هنوز محاسبه‌پذیر نیستند و اطمینان سیگنال کمتر است."
            )

        return SignalResult(
            symbol=symbol,
            ins_code=ins_code,
            action=action,
            action_fa=action_fa,
            score=round(score, 4),
            confidence=confidence,
            reasons=reasons,
            votes=votes,
            price=price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            atr=atr_value,
            market_open=market_open,
            as_of=as_of,
            data_date=bars[-1].date,
            summary_fa=summary,
            buy_votes=buy_votes,
            sell_votes=sell_votes,
            neutral_votes=neutral_votes,
            market_note_fa=market_note_fa,
        )

    # ------------------------------------------------------------------ #
    # Confidence and summary
    # ------------------------------------------------------------------ #
    def _confidence(self, score: float, action: str, votes: list[Vote], atr_pct: Optional[float]) -> float:
        strength = abs(score)
        if action == "HOLD":
            threshold = max(abs(self.buy_threshold), abs(self.sell_threshold), 1e-9)
            base = 85.0 - 50.0 * min(1.0, strength / threshold)
            direction = 0
        else:
            thr = self.buy_threshold if action == "BUY" else abs(self.sell_threshold)
            room = max(1e-9, 1.0 - thr)
            base = 50.0 + 45.0 * min(1.0, max(0.0, strength - thr) / room)
            direction = 1 if action == "BUY" else -1

        # Agreement: how much of the active (non-neutral) weight points the same way.
        active = [v for v in votes if _sign(v.score) != 0]
        active_weight = sum(v.weight for v in active)
        if active_weight > 0:
            if direction == 0:
                buy_w = sum(v.weight for v in active if v.score > 0)
                sell_w = sum(v.weight for v in active if v.score < 0)
                agreement = 1.0 - abs(buy_w - sell_w) / active_weight
            else:
                agree_w = sum(v.weight for v in active if _sign(v.score) == direction)
                agreement = agree_w / active_weight
            base *= 0.80 + 0.20 * agreement

        # High volatility lowers confidence in any direction.
        if atr_pct is not None and atr_pct > 5.0:
            base *= 0.90

        return round(max(5.0, min(95.0, base)), 1)

    def _summary(
        self, score: float, action: str, confidence: float, buy: int, sell: int, neutral: int
    ) -> str:
        conf = fa_digits(f"{confidence:.0f}")
        if action == "HOLD":
            base = (
                f"سیگنال «نگه دار» با اطمینان {conf}٪ — امتیاز خالص {fa_number(score, 2)} "
                f"در محدوده خنثی است (کمتر از آستانه خرید {fa_number(self.buy_threshold, 2)} و "
                f"بیشتر از آستانه فروش {fa_number(self.sell_threshold, 2)}). "
            )
        else:
            base = (
                f"سیگنال «{ACTION_FA[action]}» با اطمینان {conf}٪ — امتیاز خالص "
                f"{fa_number(score, 2)} (آستانه {fa_number(self.buy_threshold if action == 'BUY' else self.sell_threshold, 2)}). "
            )
        base += (
            f"{fa_digits(buy)} نشانگر موافق خرید، {fa_digits(sell)} نشانگر موافق فروش و "
            f"{fa_digits(neutral)} نشانگر خنثی."
        )
        return base

    # ------------------------------------------------------------------ #
    # Individual indicators. Each returns (score, reason_fa, details, extra)
    # ------------------------------------------------------------------ #
    def _eval_sma(self, ctx: dict) -> tuple[float, str, dict, dict]:
        closes = ctx["closes"]
        price = ctx["price"]
        s20 = sma(closes, 20)
        s50 = sma(closes, 50)
        a20, a50 = s20[-1], s50[-1]
        n = len(closes)
        if a20 is None:
            return 0.0, f"داده کافی برای میانگین متحرک ۲۰روزه نیست ({fa_digits(n)} کندل).", {}, {}
        details = {"sma20": a20, "sma50": a50}

        cross_up = cross_down = False
        for i in range(max(1, n - 3), n):
            if None in (s20[i], s50[i], s20[i - 1], s50[i - 1]):
                continue
            if s20[i - 1] <= s50[i - 1] and s20[i] > s50[i]:  # type: ignore[operator]
                cross_up = True
            if s20[i - 1] >= s50[i - 1] and s20[i] < s50[i]:  # type: ignore[operator]
                cross_down = True
        details["cross_up"] = cross_up
        details["cross_down"] = cross_down

        if a50 is None:
            if price > a20:
                return (
                    0.4,
                    f"قیمت ({fa_number(price)}) بالای SMA۲۰ ({fa_number(a20)}) است؛ "
                    "میانگین ۵۰روزه هنوز داده کافی ندارد.",
                    details,
                    {},
                )
            return (
                -0.4,
                f"قیمت ({fa_number(price)}) زیر SMA۲۰ ({fa_number(a20)}) است؛ "
                "میانگین ۵۰روزه هنوز داده کافی ندارد.",
                details,
                {},
            )

        if price > a20 > a50:
            score = 0.7
            reason = (
                f"قیمت بالای SMA۲۰ ({fa_number(a20)}) و SMA۵۰ ({fa_number(a50)}) است و "
                "میانگین کوتاه‌مدت بالای میانگین بلندمدت قرار دارد؛ ساختار روند صعودی است."
            )
        elif price < a20 < a50:
            score = -0.7
            reason = (
                f"قیمت زیر SMA۲۰ ({fa_number(a20)}) و SMA۵۰ ({fa_number(a50)}) است و "
                "میانگین کوتاه‌مدت زیر میانگین بلندمدت قرار دارد؛ ساختار روند نزولی است."
            )
        elif price > a20:
            score = 0.3
            reason = f"قیمت بالای SMA۲۰ ({fa_number(a20)}) است، اما SMA۵۰ ({fa_number(a50)}) هنوز بالاتر از آن است."
        elif price < a20:
            score = -0.3
            reason = f"قیمت زیر SMA۲۰ ({fa_number(a20)}) است، اما SMA۵۰ ({fa_number(a50)}) هنوز پایین‌تر از آن است."
        else:
            score = 0.0
            reason = f"قیمت روی SMA۲۰ ({fa_number(a20)}) قرار دارد؛ سیگنال جهت‌دار ندارد."

        if cross_up:
            score = max(score, 0.9)
            reason += " تقاطع صعودی SMA۲۰ با SMA۵۰ در سه روز اخیر رخ داده است."
        elif cross_down:
            score = min(score, -0.9)
            reason += " تقاطع نزولی SMA۲۰ با SMA۵۰ در سه روز اخیر رخ داده است."
        return score, reason, details, {}

    def _eval_ema(self, ctx: dict) -> tuple[float, str, dict, dict]:
        closes = ctx["closes"]
        price = ctx["price"]
        e12 = ema(closes, 12)
        e26 = ema(closes, 26)
        a12, a26 = e12[-1], e26[-1]
        n = len(closes)
        if a12 is None or a26 is None:
            return 0.0, "داده کافی برای EMA۱۲ و EMA۲۶ وجود ندارد.", {}, {}
        details = {"ema12": a12, "ema26": a26}

        cross_up = cross_down = False
        for i in range(max(1, n - 3), n):
            if None in (e12[i], e26[i], e12[i - 1], e26[i - 1]):
                continue
            if e12[i - 1] <= e26[i - 1] and e12[i] > e26[i]:  # type: ignore[operator]
                cross_up = True
            if e12[i - 1] >= e26[i - 1] and e12[i] < e26[i]:  # type: ignore[operator]
                cross_down = True

        if a12 > a26 and price > a12:
            score = 0.6
            reason = (
                f"EMA۱۲ ({fa_number(a12)}) بالای EMA۲۶ ({fa_number(a26)}) و قیمت بالای EMA۱۲ است؛ "
                "مومنتوم کوتاه‌مدت صعودی است."
            )
        elif a12 > a26:
            score = 0.2
            reason = (
                f"EMA۱۲ ({fa_number(a12)}) بالای EMA۲۶ ({fa_number(a26)}) است، اما قیمت زیر EMA۱۲ "
                "قرار گرفته؛ اصلاح قیمتی در روند صعودی."
            )
        elif a12 < a26 and price < a12:
            score = -0.6
            reason = (
                f"EMA۱۲ ({fa_number(a12)}) زیر EMA۲۶ ({fa_number(a26)}) و قیمت زیر EMA۱۲ است؛ "
                "مومنتوم کوتاه‌مدت نزولی است."
            )
        else:
            score = -0.2
            reason = (
                f"EMA۱۲ ({fa_number(a12)}) زیر EMA۲۶ ({fa_number(a26)}) است، اما قیمت بالای EMA۱۲ "
                "قرار گرفته؛ بازگشت قیمتی در روند نزولی."
            )

        if cross_up:
            score = max(score, 0.9)
            reason += " تقاطع صعودی EMA۱۲ با EMA۲۶ در سه روز اخیر رخ داده است."
        elif cross_down:
            score = min(score, -0.9)
            reason += " تقاطع نزولی EMA۱۲ با EMA۲۶ در سه روز اخیر رخ داده است."
        return score, reason, details, {}

    def _eval_rsi(self, ctx: dict) -> tuple[float, str, dict, dict]:
        closes = ctx["closes"]
        series = rsi(closes, 14)
        value = series[-1]
        if value is None:
            return 0.0, "داده کافی برای محاسبه RSI۱۴ وجود ندارد.", {}, {}
        details = {"rsi14": value}
        if value <= 30:
            score = 0.9
            zone = "محدوده اشباع فروش (زیر ۳۰)؛ احتمال بازگشت صعودی وجود دارد"
        elif value < 45:
            score = 0.3
            zone = "نزدیک محدوده اشباع فروش؛ فشار فروش در حال کاهش است"
        elif value <= 55:
            score = 0.0
            zone = "در ناحیه میانی؛ سیگنال جهت‌دار نمی‌دهد"
        elif value < 70:
            score = -0.2
            zone = "در نیمه بالایی محدوده؛ خریداران فعال‌اند اما هنوز اشباع خرید نیست"
        else:
            score = -0.85
            zone = "محدوده اشباع خرید (بالای ۷۰)؛ ریسک اصلاح قیمت وجود دارد"
        reason = f"RSI ۱۴روزه {fa_number(value, 1)} است: {zone}."
        return score, reason, details, {}

    def _eval_macd(self, ctx: dict) -> tuple[float, str, dict, dict]:
        closes = ctx["closes"]
        line, sig, hist = macd(closes, 12, 26, 9)
        h_now, h_prev = hist[-1], hist[-2] if len(hist) > 1 else None
        if h_now is None or sig[-1] is None or h_prev is None:
            return 0.0, "داده کافی برای محاسبه MACD وجود ندارد.", {}, {}
        details = {"macd": line[-1], "signal": sig[-1], "hist": h_now}

        cross_up = cross_down = False
        for i in range(max(1, len(hist) - 3), len(hist)):
            if hist[i] is None or hist[i - 1] is None:
                continue
            if hist[i - 1] <= 0 < hist[i]:  # type: ignore[operator]
                cross_up = True
            if hist[i - 1] >= 0 > hist[i]:  # type: ignore[operator]
                cross_down = True

        if cross_up:
            score = 1.0
            reason = "تقاطع صعودی MACD با خط سیگنال در سه روز اخیر رخ داده است؛ مومنتوم صعودی تازه."
        elif cross_down:
            score = -1.0
            reason = "تقاطع نزولی MACD با خط سیگنال در سه روز اخیر رخ داده است؛ مومنتوم نزولی تازه."
        elif h_now > 0:
            if h_now >= h_prev:
                score = 0.7
                reason = "MACD بالای خط سیگنال است و هیستوگرام در حال افزایش است؛ مومنتوم صعودی تقویت می‌شود."
            else:
                score = 0.3
                reason = "MACD بالای خط سیگنال است، اما هیستوگرام در حال کاهش است؛ مومنتوم صعودی ضعیف می‌شود."
        elif h_now < 0:
            if h_now <= h_prev:
                score = -0.7
                reason = "MACD زیر خط سیگنال است و هیستوگرام در حال کاهش است؛ مومنتوم نزولی تقویت می‌شود."
            else:
                score = -0.3
                reason = "MACD زیر خط سیگنال است، اما هیستوگرام در حال افزایش است؛ مومنتوم نزولی ضعیف می‌شود."
        else:
            score = 0.0
            reason = "MACD روی خط سیگنال قرار دارد؛ سیگنال جهت‌دار ندارد."

        reason += (
            f" (MACD = {fa_number(line[-1], 1)}، خط سیگنال = {fa_number(sig[-1], 1)}، "
            f"هیستوگرام = {fa_number(h_now, 1)})"
        )
        return score, reason, details, {}

    def _eval_bollinger(self, ctx: dict) -> tuple[float, str, dict, dict]:
        closes = ctx["closes"]
        price = ctx["price"]
        mid, upper, lower = bollinger(closes, 20, 2.0)
        m, u, l = mid[-1], upper[-1], lower[-1]
        if m is None or u is None or l is None or u <= l:
            return 0.0, "داده کافی برای باند بولینگر ۲۰روزه وجود ندارد.", {}, {}
        pct_b = (price - l) / (u - l)
        details = {"middle": m, "upper": u, "lower": l, "pct_b": pct_b}
        bands = (
            f"باند پایین {fa_number(l)}، میانه {fa_number(m)}، باند بالا {fa_number(u)}"
        )
        if pct_b <= 0:
            score = 0.9
            reason = f"قیمت زیر باند پایین بولینگر است ({bands})؛ فشار فروش افراطی، احتمال بازگشت صعودی."
        elif pct_b < 0.2:
            score = 0.45
            reason = f"قیمت در نزدیکی باند پایین بولینگر است ({bands})؛ احتمال بازگشت صعودی."
        elif pct_b > 1:
            score = -0.9
            reason = f"قیمت بالای باند بالای بولینگر است ({bands})؛ خرید افراطی، احتمال اصلاح قیمت."
        elif pct_b > 0.8:
            score = -0.45
            reason = f"قیمت در نزدیکی باند بالای بولینگر است ({bands})؛ احتمال اصلاح قیمت."
        else:
            score = 0.0
            reason = f"قیمت داخل باندهای بولینگر قرار دارد ({bands})؛ سیگنال جهت‌دار ندارد."
        return score, reason, details, {}

    def _eval_stochastic(self, ctx: dict) -> tuple[float, str, dict, dict]:
        k, d = stochastic(ctx["highs"], ctx["lows"], ctx["closes"], 14, 3, 3)
        k_now, d_now = k[-1], d[-1]
        if k_now is None or d_now is None:
            return 0.0, "داده کافی برای استوکاستیک (۱۴،۳،۳) وجود ندارد.", {}, {}
        details = {"k": k_now, "d": d_now}
        if k_now <= 20 and k_now > d_now:
            score = 0.9
            zone = "در محدوده اشباع فروش (زیر ۲۰) و تقاطع صعودی %K با %D؛ احتمال بازگشت صعودی"
        elif k_now <= 20:
            score = 0.6
            zone = "در محدوده اشباع فروش (زیر ۲۰)؛ احتمال بازگشت صعودی"
        elif k_now >= 80 and k_now < d_now:
            score = -0.9
            zone = "در محدوده اشباع خرید (بالای ۸۰) و تقاطع نزولی %K با %D؛ احتمال اصلاح قیمت"
        elif k_now >= 80:
            score = -0.6
            zone = "در محدوده اشباع خرید (بالای ۸۰)؛ احتمال اصلاح قیمت"
        elif k_now > d_now:
            score = 0.2
            zone = "در ناحیه میانی و بالای خط %D؛ فشار خرید ملایم"
        elif k_now < d_now:
            score = -0.2
            zone = "در ناحیه میانی و زیر خط %D؛ فشار فروش ملایم"
        else:
            score = 0.0
            zone = "در ناحیه میانی و روی خط %D؛ خنثی"
        reason = f"استوکاستیک: %K = {fa_number(k_now, 1)} و %D = {fa_number(d_now, 1)}؛ {zone}."
        return score, reason, details, {}

    def _eval_trend(self, ctx: dict) -> tuple[float, str, dict, dict]:
        info = detect_trend(ctx["closes"], 20)
        if info is None:
            return 0.0, "داده کافی برای تشخیص روند ۲۰روزه وجود ندارد.", {}, {}
        details = {
            "direction": info.direction,
            "slope_pct_per_day": info.slope_pct_per_day,
            "r2": info.r2,
            "strength": info.strength,
        }
        slope = fa_number(info.slope_pct_per_day, 2)
        r2 = fa_number(info.r2, 2)
        if info.direction == "up":
            reason = (
                f"روند ۲۰روزه صعودی است؛ شیب خط روند {slope}٪ در روز با ضریب تعیین {r2} "
                "(نزدیک به ۱ یعنی روند منظم‌تر)."
            )
        elif info.direction == "down":
            reason = (
                f"روند ۲۰روزه نزولی است؛ شیب خط روند {slope}٪ در روز با ضریب تعیین {r2} "
                "(نزدیک به ۱ یعنی روند منظم‌تر)."
            )
        else:
            reason = (
                f"روند ۲۰روزه بدون جهت مشخص (خنثی) است؛ شیب خط روند {slope}٪ در روز با "
                f"ضریب تعیین {r2}. "
            )
        return info.score, reason, details, {}

    def _eval_support_resistance(self, ctx: dict) -> tuple[float, str, dict, dict]:
        price = ctx["price"]
        sr = support_resistance(ctx["highs"], ctx["lows"], ctx["closes"], lookback=60)
        details = {
            "support": sr.support,
            "resistance": sr.resistance,
            "broken_resistance": sr.broken_resistance,
            "broken_support": sr.broken_support,
        }
        sup_txt = fa_number(sr.support) if sr.support else "نامشخص"
        res_txt = fa_number(sr.resistance) if sr.resistance else "نامشخص"
        if price <= 0:
            return 0.0, "قیمت معتبر برای تحلیل حمایت و مقاومت موجود نیست.", details, {}
        if sr.broken_resistance:
            return (
                0.9,
                f"قیمت با شکستن سطح مقاومت قبلی ({fa_number(sr.resistance)}) به بالا وارد محدوده جدید شده است.",
                details,
                {},
            )
        if sr.broken_support:
            return (
                -0.9,
                f"قیمت سطح حمایت قبلی ({fa_number(sr.support)}) را به سمت پایین شکسته است؛ ریسک ادامه افت.",
                details,
                {},
            )
        score = 0.0
        parts: list[str] = []
        if sr.dist_support_pct is not None:
            if sr.dist_support_pct <= 2.0:
                score += 0.5
                parts.append(f"قیمت تنها {fa_number(sr.dist_support_pct, 1)}٪ بالای حمایت {sup_txt} است (نزدیک به سطح حمایت)")
            elif sr.dist_support_pct <= 4.0:
                score += 0.25
                parts.append(f"قیمت {fa_number(sr.dist_support_pct, 1)}٪ بالای حمایت {sup_txt} است")
            else:
                parts.append(f"نزدیک‌ترین حمایت {sup_txt} ({fa_number(sr.dist_support_pct, 1)}٪ پایین‌تر) است")
        if sr.dist_resistance_pct is not None:
            if sr.dist_resistance_pct <= 2.0:
                score -= 0.5
                parts.append(f"قیمت تنها {fa_number(sr.dist_resistance_pct, 1)}٪ زیر مقاومت {res_txt} است (نزدیک به سقف مقاومت)")
            elif sr.dist_resistance_pct <= 4.0:
                score -= 0.25
                parts.append(f"قیمت {fa_number(sr.dist_resistance_pct, 1)}٪ زیر مقاومت {res_txt} است")
            else:
                parts.append(f"نزدیک‌ترین مقاومت {res_txt} ({fa_number(sr.dist_resistance_pct, 1)}٪ بالاتر) است")
        if not parts:
            return 0.0, "سطح حمایت یا مقاومت نزدیکی در ۶۰ روز اخیر شناسایی نشد.", details, {}
        score = _clamp(score)
        if score >= 0.25:
            conclusion = "موقعیت قیمت به حمایت نزدیک‌تر است؛ مستعد خرید در پولبک."
        elif score <= -0.25:
            conclusion = "موقعیت قیمت به مقاومت نزدیک‌تر است؛ ریسک برگشت از سقف."
        else:
            conclusion = "قیمت در میانه محدوده حمایت و مقاومت قرار دارد."
        reason = "؛ ".join(parts) + ". " + conclusion
        return score, reason, details, {}

    def _eval_volume(self, ctx: dict) -> tuple[float, str, dict, dict]:
        volumes = ctx["volumes"]
        closes = ctx["closes"]
        rel = relative_volume(volumes, 20)
        if rel is None:
            return 0.0, "داده کافی برای مقایسه حجم معاملات با میانگین ۲۰روزه وجود ندارد.", {}, {}
        details = {"relative_volume": rel, "latest_volume": volumes[-1]}
        change_pct = 0.0
        if len(closes) >= 2 and closes[-2] > 0:
            change_pct = (closes[-1] - closes[-2]) / closes[-2] * 100.0
        details["change_pct"] = change_pct
        rel_txt = fa_number(rel, 2)
        if rel < 0.6:
            return (
                0.0,
                f"حجم معاملات آخرین روز {rel_txt} برابر میانگین ۲۰روزه است؛ حجم کم، تأیید حجمی ضعیف.",
                details,
                {},
            )
        if abs(change_pct) < 0.1:
            return (
                0.0,
                f"حجم معاملات {rel_txt} برابر میانگین ۲۰روزه است، اما تغییر قیمت ناچیز ({fa_pct(change_pct)}) است؛ "
                "جهت‌گیری مشخصی را تأیید نمی‌کند.",
                details,
                {},
            )
        direction = 1 if change_pct > 0 else -1
        if rel >= 2.0:
            score = float(direction)
        else:
            score = direction * min(1.0, 0.35 * rel)
        if direction > 0:
            reason = (
                f"حجم معاملات {rel_txt} برابر میانگین ۲۰روزه است و افزایش قیمت ({fa_pct(change_pct)}) را "
                "با حجم بالا تأیید می‌کند."
            )
        else:
            reason = (
                f"حجم معاملات {rel_txt} برابر میانگین ۲۰روزه است و کاهش قیمت ({fa_pct(change_pct)}) را "
                "با حجم بالا تأیید می‌کند."
            )
        return score, reason, details, {}

    def _eval_nav(self, ctx: dict) -> tuple[float, str, dict, dict]:
        price = ctx["price"]
        nav = ctx.get("nav")
        bubble = nav_bubble(price, nav)
        if bubble is None:
            return (
                0.0,
                "مقدار NAV برای این صندوق در دسترس نیست؛ حباب محاسبه نشد و این نشانگر خنثی در نظر گرفته شد.",
                {"nav": nav, "bubble_pct": None},
                {},
            )
        details = {"nav": float(nav), "bubble_pct": bubble}
        nav_txt = fa_number(nav)
        if bubble <= -3:
            score = 0.8
            reason = (
                f"قیمت {fa_number(abs(bubble), 1)}٪ پایین‌تر از NAV ({nav_txt}) معامله می‌شود "
                "(تخفیف نسبت به ارزش ذاتی)؛ جذاب برای خرید."
            )
        elif bubble < 0:
            score = 0.25
            reason = f"قیمت {fa_number(abs(bubble), 1)}٪ پایین‌تر از NAV ({nav_txt}) است؛ تخفیف جزئی."
        elif bubble <= 3:
            score = 0.0
            reason = f"قیمت تقریباً برابر NAV ({nav_txt}) است (حباب {fa_pct(bubble)})؛ فشار حباب وجود ندارد."
        elif bubble <= 8:
            score = -0.3
            reason = f"قیمت {fa_pct(bubble)} بالاتر از NAV ({nav_txt}) است؛ حباب مثبت جزئی."
        elif bubble <= 15:
            score = -0.55
            reason = f"حباب قیمت نسبت به NAV ({nav_txt}) برابر {fa_pct(bubble)} است؛ گران‌تر از ارزش ذاتی."
        elif bubble <= 25:
            score = -0.8
            reason = f"حباب قیمت نسبت به NAV ({nav_txt}) برابر {fa_pct(bubble)} است؛ ریسک اصلاح قیمت به سمت NAV بالا است."
        else:
            score = -1.0
            reason = (
                f"حباب قیمت نسبت به NAV ({nav_txt}) برابر {fa_pct(bubble)} است؛ بسیار بالاتر از ارزش ذاتی، "
                "ریسک اصلاح قیمت جدی است."
            )
        return score, reason, details, {}

    def _eval_atr(self, ctx: dict) -> tuple[float, str, dict, dict]:
        highs, lows, closes = ctx["highs"], ctx["lows"], ctx["closes"]
        price = ctx["price"]
        series = atr(highs, lows, closes, 14)
        value = series[-1]
        if value is None or price <= 0:
            return 0.0, "داده کافی برای محاسبه ATR۱۴ وجود ندارد.", {}, {}
        atr_pct = value / price * 100.0
        details = {"atr14": value, "atr_pct": atr_pct}
        if atr_pct > 5.0:
            level = "بسیار بالا؛ نوسان شدید است و اطمینان سیگنال کاهش می‌یابد"
        elif atr_pct > 3.0:
            level = "بالاتر از حد معمول؛ مدیریت ریسک و حد ضرر مهم است"
        elif atr_pct < 1.0:
            level = "کم؛ نوسان آرام است"
        else:
            level = "متعارف"
        reason = (
            f"نوسان روزانه (ATR۱۴) {fa_number(value)} ریال معادل {fa_pct(atr_pct)} قیمت است: {level}. "
            "این نشانگر جهت نمی‌دهد و فقط برای حد ضرر و اطمینان استفاده می‌شود."
        )
        return 0.0, reason, details, {"atr": value, "atr_pct": atr_pct}
