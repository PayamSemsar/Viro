"""Curated catalog of Iranian gold ETFs (funds backed by gold / gold coin).

Only gold funds belong in Viro. Each entry is:

    (Persian ticker, Latin ticker, full Persian name, known TSETMC insCode or "")

The insCode is verified at runtime with TSETMC's instrument search; the value
here is only a fallback hint. If TSETMC adds new gold funds, add a row here.
"""

from __future__ import annotations

GOLD_FUNDS: tuple[tuple[str, str, str, str], ...] = (
    ("عیار", "AYAR", "صندوق طلای عیار مفید", "34144395039913456"),
    ("طلا", "TALA", "صندوق پشتوانه طلای لوتوس", "46700660505281784"),
    ("کهربا", "KAHROBA", "صندوق کالای کهربا", "25559236668122210"),
    ("مثقال", "MESGHAL", "صندوق کالای آگاه", "32469128621155736"),
    ("گنج", "GANJ", "صندوق طلای کیمیا زرین کاردان", "58514988269776425"),
    ("گوهر", "GOHAR", "صندوق کالای کیان", "12390706505809150"),
    ("جواهر", "JAVAHER", "صندوق کالای دنای زاگرس", "38544104313215500"),
    ("زروان", "ZARVAN", "صندوق کالای ویستا", "28255729477187164"),
    ("تابش", "TABESH", "صندوق کالای تابان تمدن", "9089296888187060"),
    ("رز ترنج", "RAZTORANJ", "صندوق کالای ترنج", "20244389840999640"),
    ("زر", "ZAR", "صندوق کالای امید ثروت ایران", "33254899395816172"),
    ("درخشان", "DERAKHSHAN", "صندوق کالای آبان", "61805666737517580"),
    ("آتش", "ATASH", "صندوق کالای کهکشان فیروزه", "56987424987755490"),
    ("ناب", "NAB", "صندوق پشتوانه طلا نهایت‌نگر", "30582275818828856"),
    ("قیراط", "GHIRAT", "صندوق کالای درفش دماوند", "6237807001018762"),
    ("گلدا", "GOLDA", "صندوق کالای پاداش", "48968268685622890"),
    ("زرگر", "ZARGAR", "صندوق کالای کارآمد", "16817885126368964"),
    ("رزگلد", "RAZGOLD", "صندوق کالای آرمان آتی", "17244733069907210"),
    ("گلدیس", "GOLDIS", "صندوق پشتوانه طلا گلدیس نوین", "68376789401977330"),
    ("مهرگلد", "MEHRGOLD", "صندوق کالای نفیس مهرگان", "48961821709187016"),
    ("قلک", "GHOLLAK", "صندوق کالای قلک", "20611778787745870"),
    ("زمرد", "EMERALD", "صندوق طلای زمرد", ""),
    ("لیان", "LIAN", "صندوق طلای لیان", ""),
    ("میراث", "MIRAS", "صندوق طلای میراث", ""),
    ("دفینه", "DAFINE", "صندوق طلای دفینه", ""),
    ("تاج", "TAJ", "صندوق طلای تاج", ""),
    ("زرایران", "ZARIRAN", "صندوق طلای زرایران", ""),
)


def catalog_rows() -> list[dict]:
    rows = []
    for order, (symbol, latin, name, ins_code) in enumerate(GOLD_FUNDS):
        rows.append(
            {
                "symbol": symbol,
                "latin_symbol": latin,
                "name": name,
                "hint_ins_code": ins_code,
                "catalog_order": order,
            }
        )
    return rows
