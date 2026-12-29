"""Small pulse of the gold-fund market and its context for the 18k signal.

The pulse is built only from the stored TSETMC quotes of the 27 gold funds
(the same data as the fund table). It is a descriptive market-context note,
not a prediction and not a causal claim about the 18k gold price.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .textfmt import fa_digits, fa_number, fa_pct

PULSE_SOURCE = "TSETMC (cdn.tsetmc.com)"
ACTION_FA = {"BUY": "خرید", "SELL": "فروش", "HOLD": "نگه دار"}


@dataclass
class BoursePulse:
    available: bool = False
    source: str = PULSE_SOURCE
    funds_total: int = 0
    funds_with_data: int = 0
    up_count: int = 0
    down_count: int = 0
    flat_count: int = 0
    avg_change_pct: Optional[float] = None
    avg_bubble_pct: Optional[float] = None
    buy_count: int = 0
    hold_count: int = 0
    sell_count: int = 0
    best_symbol: str = ""
    best_change_pct: Optional[float] = None
    worst_symbol: str = ""
    worst_change_pct: Optional[float] = None
    message_fa: str = ""


def build_bourse_pulse(quotes: Sequence[object]) -> BoursePulse:
    """Summarise the stored fund quotes into a small market pulse."""
    pulse = BoursePulse()
    if not quotes:
        pulse.message_fa = (
            "فعال نیست: هنوز داده‌ای از TSETMC ذخیره نشده است. منبع آماده اتصال: "
            "TSETMC (cdn.tsetmc.com) — با «به‌روزرسانی» پر می‌شود."
        )
        return pulse

    pulse.funds_total = len(quotes)
    with_data = []
    for q in quotes:
        action = getattr(q, "action", None)
        if action == "BUY":
            pulse.buy_count += 1
        elif action == "SELL":
            pulse.sell_count += 1
        elif action == "HOLD":
            pulse.hold_count += 1
        price = float(getattr(q, "price", 0.0) or 0.0)
        change = getattr(q, "change_pct", None)
        if price > 0 and change is not None:
            with_data.append(q)

    if not with_data:
        pulse.message_fa = (
            "فعال نیست: داده معتبری از TSETMC برای صندوق‌های طلا ذخیره نشده است. "
            "منبع آماده اتصال: TSETMC (cdn.tsetmc.com) — با «به‌روزرسانی» پر می‌شود."
        )
        return pulse

    pulse.available = True
    pulse.funds_with_data = len(with_data)
    changes = [float(getattr(q, "change_pct") or 0.0) for q in with_data]
    pulse.avg_change_pct = sum(changes) / len(changes)
    pulse.up_count = sum(1 for c in changes if c > 0.005)
    pulse.down_count = sum(1 for c in changes if c < -0.005)
    pulse.flat_count = len(changes) - pulse.up_count - pulse.down_count

    bubbles = [
        float(getattr(q, "bubble_pct"))
        for q in with_data
        if getattr(q, "bubble_pct", None) is not None
    ]
    pulse.avg_bubble_pct = (sum(bubbles) / len(bubbles)) if bubbles else None

    best = max(with_data, key=lambda q: float(getattr(q, "change_pct") or 0.0))
    worst = min(with_data, key=lambda q: float(getattr(q, "change_pct") or 0.0))
    pulse.best_symbol = str(getattr(best, "symbol", ""))
    pulse.best_change_pct = float(getattr(best, "change_pct") or 0.0)
    pulse.worst_symbol = str(getattr(worst, "symbol", ""))
    pulse.worst_change_pct = float(getattr(worst, "change_pct") or 0.0)

    bubble_txt = (
        f" و میانگین حباب NAV {fa_pct(pulse.avg_bubble_pct)}"
        if pulse.avg_bubble_pct is not None
        else " (حباب NAV در دسترس نیست)"
    )
    pulse.message_fa = (
        f"{fa_digits(pulse.funds_with_data)} صندوق از {fa_digits(pulse.funds_total)} صندوق داده دارند؛ "
        f"میانگین تغییر روز {fa_pct(pulse.avg_change_pct)} "
        f"({fa_digits(pulse.up_count)} صعودی، {fa_digits(pulse.down_count)} نزولی، "
        f"{fa_digits(pulse.flat_count)} بی‌تغییر){bubble_txt}."
    )
    return pulse


def pulse_effect_fa(pulse: BoursePulse, action: str) -> str:
    """Describe how the gold-fund market pulse relates to the 18k signal."""
    action_fa = ACTION_FA.get(action, action or "—")
    if not pulse.available:
        return (
            f"وضعیت بورس: فعال نیست — داده‌ای از صندوق‌های طلا در دسترس نیست (منبع آماده: {pulse.source}). "
            "به همین دلیل وضعیت بورس روی سیگنال ۱۸ عیار لحاظ نشد."
        )

    avg = pulse.avg_change_pct or 0.0
    if avg > 0.05:
        market_dir = "مثبت"
    elif avg < -0.05:
        market_dir = "منفی"
    else:
        market_dir = "خنثی"

    if action == "BUY":
        if avg > 0.05:
            relation = "هم‌جهت با سیگنال خرید است (تقاضای صندوق‌های طلا امروز مثبت بوده)"
        elif avg < -0.05:
            relation = "مخالف سیگنال خرید است (صندوق‌های طلا امروز منفی بوده‌اند؛ احتیاط بیشتر لازم است)"
        else:
            relation = "خنثی است و تأیید یا رد روشنی برای سیگنال خرید نیست"
    elif action == "SELL":
        if avg < -0.05:
            relation = "هم‌جهت با سیگنال فروش است (فشار فروش در صندوق‌های طلا دیده می‌شود)"
        elif avg > 0.05:
            relation = "مخالف سیگنال فروش است (صندوق‌های طلا امروز مثبت بوده‌اند)"
        else:
            relation = "خنثی است و تأیید یا رد روشنی برای سیگنال فروش نیست"
    else:
        relation = "سیگنال نگه دار است؛ این وضعیت فقط زمینه بازار را نشان می‌دهد"

    bubble_txt = (
        f"میانگین حباب NAV {fa_pct(pulse.avg_bubble_pct)} است"
        if pulse.avg_bubble_pct is not None
        else "حباب NAV در دسترس نیست"
    )
    return (
        f"وضعیت بورس (منبع {pulse.source}): میانگین تغییر روز صندوق‌های طلا {fa_pct(pulse.avg_change_pct)} "
        f"({fa_digits(pulse.up_count)} صعودی، {fa_digits(pulse.down_count)} نزولی) و {bubble_txt}. "
        f"این وضعیت {market_dir} است و با سیگنال ۱۸ عیار «{action_fa}» {relation}. "
        "قیمت ۱۸ عیار و صندوق‌های طلا هر دو به طلا وابسته‌اند؛ این هم‌سویی یا واگرایی زمینه بازار است و علت قطعی نیست."
    )
