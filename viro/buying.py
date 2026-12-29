"""Static guide: where to buy 18-karat gold in Iran.

This list is general information only. No price, fee or stock is shown here:
those change often and must be checked with each channel before buying.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BuyChannel:
    name: str
    kind: str  # "آنلاین" | "بورس" | "حضوری"
    domain: str  # empty when the channel has no single website
    url: str  # empty when there is no single website
    description: str


BUY_DISCLAIMER = (
    "این فهرست فقط راهنمای عمومی است و توصیه به یک کانال خاص نیست. قیمت، کارمزد، "
    "اجرت ساخت و شرایط تحویل را در خود هر کانال یا از اتحادیه/مرجع رسمی بپرسید. "
    "ویرو برای این کانال‌ها قیمت یا کارمزد نمایش نمی‌دهد. پیش از خرید، مجوز و اصالت "
    "فروشنده را بررسی کنید."
)

BUY_CHANNELS: tuple[BuyChannel, ...] = (
    BuyChannel(
        name="طلاسی",
        kind="آنلاین",
        domain="talasea.ir",
        url="https://talasea.ir",
        description=(
            "خرید و فروش آنلاین طلای آب‌شده ۱۸ عیار با قیمت روز طلا از مبلغ کم؛ "
            "امکان تحویل فیزیکی هم دارد."
        ),
    ),
    BuyChannel(
        name="صندوق‌های طلای بورس",
        kind="بورس",
        domain="",
        url="",
        description=(
            "خرید از طریق کارگزاری بورس؛ ۲۷ صندوق طلا با قیمت، NAV و سیگنال در جدول "
            "پایین همین صفحه آمده است. برای خرید به کد بورسی نیاز دارید."
        ),
    ),
    BuyChannel(
        name="طلافروشی دارای مجوز",
        kind="حضوری",
        domain="",
        url="",
        description=(
            "خرید فیزیکی طلای ۱۸ عیار؛ فاکتور رسمی، عیار، اجرت ساخت و مالیات را "
            "در محل بررسی کنید."
        ),
    ),
    BuyChannel(
        name="داریک",
        kind="آنلاین",
        domain="daric.gold",
        url="https://daric.gold",
        description=(
            "سامانه آنلاین خرید و فروش طلا و طلای آب‌شده؛ مجوز وزارت صمت را در سایت "
            "خودش اعلام می‌کند. مجوز و کارمزد را خودتان بررسی کنید."
        ),
    ),
    BuyChannel(
        name="گلدیکا",
        kind="آنلاین",
        domain="goldika.ir",
        url="https://goldika.ir",
        description=(
            "خرید و فروش آنلاین طلای آب‌شده و شمش؛ کارمزد، شرایط تحویل و مجوزها را "
            "در سایت خودش بررسی کنید."
        ),
    ),
    BuyChannel(
        name="طلایی‌شو",
        kind="آنلاین",
        domain="talaeshow.com",
        url="https://talaeshow.com",
        description=(
            "خرید آنلاین طلای ۱۸ و ۲۴ عیار و نقره با امکان تحویل فیزیکی؛ شرایط و "
            "هزینه‌ها را در سایت خودش بررسی کنید."
        ),
    ),
)
