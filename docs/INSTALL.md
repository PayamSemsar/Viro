# راهنمای نصب و اجرا

## پیش‌نیازها

- **Python 3.11 یا بالاتر** (توسعه و تست با Python 3.12 انجام شده است).
- اتصال اینترنت برای دریافت داده از TSETMC (`https://cdn.tsetmc.com`). برای مشاهده داده ذخیره‌شده، اینترنت لازم نیست.
- ویندوز ۱۰/۱۱ (۶۴ بیتی) یا توزیع‌های رایج لینوکس با محیط گرافیکی.

وابستگی‌های پایتون: `requests` و `PySide6` (فایل `requirements.txt`). فونت Vazirmatn در `viro/resources/fonts/` همراه برنامه است و نصب جداگانه لازم ندارد.

## ویندوز

### روش سریع (پیشنهادی)

1. Python را از [python.org](https://www.python.org/downloads/) نصب کنید و در صفحه اول گزینه **Add python.exe to PATH** را فعال کنید.
2. روی فایل `run.bat` در پوشه پروژه دوبار کلیک کنید.
   - بار اول `.venv` ساخته می‌شود، `pip install -r requirements.txt` اجرا می‌شود و سپس برنامه باز می‌شود.
   - اجراهای بعدی مستقیم برنامه را باز می‌کنند.

### روش دستی (PowerShell یا CMD)

```bat
cd مسیر\پروژه
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe run.py
```

اگر پشت پروکسی هستید، پیش از نصب متغیرهای `HTTPS_PROXY` و `HTTP_PROXY` را تنظیم کنید. اجرای برنامه به پروکسی نیازی ندارد، ولی اگر TSETMC از شبکه شما فیلتر یا مسدود است، برنامه پیام «اتصال به TSETMC برقرار نشد» را نشان می‌دهد و از داده ذخیره‌شده استفاده می‌کند.

## لینوکس

### بسته‌های سیستمی لازم برای Qt

PySide6 به کتابخانه‌های سیستمی نیاز دارد. روی Ubuntu/Debian:

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip \
  libgl1 libegl1 libglib2.0-0t64 libxkbcommon0 libfontconfig1 libdbus-1-3 \
  libopengl0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
  libxcb-render-util0 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0
```

نام بسته `libglib2.0-0t64` مخصوص Ubuntu 24.04 است؛ در نسخه‌های قدیمی‌تر `libglib2.0-0` را نصب کنید. روی Fedora:

```bash
sudo dnf install python3-pip mesa-libGL mesa-libEGL fontconfig libxkbcommon-x11 xcb-util-cursor
```

اگر خطای `libGL.so.1: cannot open shared object file` یا `libEGL.so.1` دیدید، بسته‌های بالا کامل نصب نشده‌اند.

### اجرا

```bash
chmod +x run.sh
./run.sh
```

یا نصب دستی:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run.py
```

## اجرای CLI (بدون رابط گرافیکی)

```bash
python -m viro.cli status
python -m viro.cli refresh --full
python -m viro.cli refresh --symbol عیار
python -m viro.cli signal --symbol عیار
python -m viro.cli signal --symbol عیار --update
python -m viro.cli backtest --symbol عیار --days 365 --tune
python -m viro.cli backtest --symbol عیار --days 365 --offline
```

`--data-dir` را می‌توانید قبل یا بعد از نام دستور بنویسید. برای نمونه: `python -m viro.cli --data-dir D:\viro_data refresh`.

کدهای خروج: `0` موفق، `2` نبود داده یا اتصال، `1` خطای غیرمنتظره.

## پوشه داده و تنظیمات

| مورد | لینوکس | ویندوز |
| --- | --- | --- |
| پوشه داده پیش‌فرض | `~/.viro` | `%LOCALAPPDATA%\Viro` |
| پایگاه داده | `viro.db` | `viro.db` |
| تنظیمات | `settings.json` | `settings.json` |
| لاگ برنامه | `viro.log` | `viro.log` |

- برای تغییر مسیر، متغیر محیطی `VIRO_DATA_DIR` را تنظیم کنید یا به برنامه آرگومان `--data-dir مسیر` بدهید:

```bash
python run.py --data-dir /path/to/data
python run.py --no-refresh          # اجرا بدون دریافت داده در شروع
```

- حذف کامل داده‌ها: پوشه داده را پاک کنید (فایل `viro.db` و در صورت وجود `viro.db-wal` و `viro.db-shm`). تنظیمات در `settings.json` ذخیره می‌شود.
- **تعطیلات رسمی:** در `settings.json` کلید `holidays` را می‌توانید با فهرست تاریخ‌های میلادی `YYYYMMDD` پر کنید؛ نمونه: `"holidays": [20261219]`.

## عیب‌یابی

| نشانه | علت احتمالی | راه‌حل |
| --- | --- | --- |
| پیام «اتصال به TSETMC برقرار نشد» | شبکه قطع است، DNS کار نمی‌کند یا `cdn.tsetmc.com` مسدود است | اتصال شبکه یا پروکسی سیستمی را بررسی کنید. داده ذخیره‌شده همچنان قابل استفاده است. |
| جدول خالی و پیام «کد نماد هنوز مشخص نشده» | اولین شناسایی نمادها بدون شبکه انجام شده | با اتصال به TSETMC دکمه «به‌روزرسانی» را بزنید. |
| برنامه باز نمی‌شود و خطای `libGL.so.1` یا `libEGL.so.1` می‌دهد | کتابخانه‌های سیستمی Qt نصب نیستند | بخش «بسته‌های سیستمی لازم برای Qt» را اجرا کنید. |
| فونت فارسی درشت، شکسته یا بدون نیم‌فاصله است | فونت Vazirmatn بارگذاری نشده | مطمئن شوید فایل‌های `viro/resources/fonts/Vazirmatn-*.ttf` موجودند. |
| اعلان دسکتاپ نمایش داده نمی‌شود | سینی سیستم در دسکتاپ شما موجود نیست یا اعلان‌ها خاموش‌اند | در تنظیمات گزینه اعلان روشن باشد؛ در بعضی محیط‌های لینوکس (مثلاً بدون سینی) ممکن است اعلان نمایش داده نشود. |
| بک‌تست می‌گوید «داده کافی موجود نیست» | تاریخچه کامل دریافت نشده یا بازه بزرگ‌تر از داده است | «دریافت کامل تاریخچه» یا `python -m viro.cli refresh --full` را اجرا کنید یا بازه را کم کنید. |
| `run.sh` می‌گوید virtual environment ساخته نشد | بسته `python3-venv` نصب نیست | `sudo apt install python3-venv` |
| در ویندوز فارسی در CMD به‌هم‌ریخته است | صفحه‌کد ترمینال | `chcp 65001` را اجرا کنید یا از برنامه گرافیکی استفاده کنید. |

## تست‌ها

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

راهنمای کامل در [TESTING.md](TESTING.md).
