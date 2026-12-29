"""TGJU client for the 18-karat gold price per gram (طلای ۱۸ عیار).

Source: TGJU (شبکه اطلاع‌رسانی طلا و ارز), a public Iranian gold/currency
site. The fixed HTTPS endpoint below is a public JSON table of the daily
gold-18 price history. The same series is used for the current price card,
the 18-karat signal and its historical backtest estimate.

Security notes
--------------
* The only host this module contacts is ``api.tgju.org`` over HTTPS; redirects
  are disabled and the response size is capped.
* The payload is decoded as JSON only; every row is validated and malformed
  rows are skipped. Nothing from the response is executed.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urlparse

import requests

from ..models import Candle

GOLD18_KEY = "GOLD18"  # reserved ins_code key in the local candles/signals tables
GOLD18_SYMBOL = "طلای ۱۸ عیار"
GOLD18_SOURCE = "TGJU"
TGJU_HOST = "api.tgju.org"
TGJU_URL = f"https://{TGJU_HOST}/v1/market/indicator/summary-table-data/geram18"
MAX_RESPONSE_BYTES = 5 * 1024 * 1024  # 5 MB (actual payload is ~0.6 MB)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Viro/1.0",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.5",
}

_TAG_RE = re.compile(r"<[^>]*>")
_TRANSLATE_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789."
)


class Gold18Error(Exception):
    """Base class for 18-karat gold price errors (Persian messages for the UI)."""


class Gold18NetworkError(Gold18Error):
    """Timeout, connection failure or non-200 status."""


class Gold18DataError(Gold18Error):
    """The server answered, but the payload is malformed or too large."""


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
def parse_price(value: Any) -> Optional[float]:
    """Parse a TGJU cell such as ``"250,367,000"`` or an HTML span into a float."""
    if value is None or isinstance(value, bool):
        return None
    text = _TAG_RE.sub("", str(value)).translate(_TRANSLATE_DIGITS)
    text = text.replace(",", "").replace("٬", "").replace(" ", "").strip()
    if not text or text in {"-", "—", "0"}:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def parse_date(value: Any) -> Optional[str]:
    """Convert TGJU's ``YYYY/MM/DD`` date to an ISO date string."""
    if value is None:
        return None
    text = str(value).strip().replace("/", "-")
    try:
        day = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None
    if day.year < 2000 or day.year > 2100:
        return None
    return day.isoformat()


def parse_summary_payload(payload: Any) -> list[Candle]:
    """Parse TGJU summary-table JSON into ascending daily candles.

    Each row has 8 columns: ``[open, low, high, close, change, change_pct,
    gregorian_date, jalali_date]`` (newest first). Prices are in rials per gram.
    Rows with a missing/invalid close or date are skipped.
    """
    if not isinstance(payload, dict):
        raise Gold18DataError("پاسخ TGJU ساختار JSON مورد انتظار را ندارد.")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise Gold18DataError("داده قیمت طلای ۱۸ عیار در پاسخ TGJU پیدا نشد.")

    by_date: dict[str, Candle] = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            continue
        date = parse_date(row[6])
        if not date:
            continue
        close = parse_price(row[3])
        if close is None or close <= 0:
            continue
        open_ = parse_price(row[0]) or close
        low = parse_price(row[1]) or min(open_, close)
        high = parse_price(row[2]) or max(open_, close)
        # Keep OHLC internally consistent so the indicators never see bad bars.
        high = max(high, open_, close)
        low = min(low, open_, close)
        if low <= 0:
            low = min(open_, close)
        by_date[date] = Candle(
            date=date,
            open=open_,
            high=high,
            low=low,
            close=close,
            last=close,
            volume=0.0,
            value=0.0,
            trades=0.0,
        )
    if not by_date:
        raise Gold18DataError("هیچ ردیف معتبری برای قیمت طلای ۱۸ عیار در پاسخ TGJU نبود.")
    return sorted(by_date.values(), key=lambda c: c.date)


def _read_limited(response: requests.Response, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_content(65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > limit:
            raise Gold18DataError("پاسخ TGJU بیش از حد مجاز بزرگ است.")
        chunks.append(chunk)
    return b"".join(chunks)


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #
class Gold18Client:
    """Minimal defensive client for the TGJU gold-18 daily table."""

    def __init__(
        self,
        session: Optional[requests.Session] = None,
        timeout: float = 12.0,
        url: str = TGJU_URL,
        retries: int = 1,
        backoff: float = 0.6,
    ) -> None:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != TGJU_HOST:
            raise ValueError("آدرس منبع طلای ۱۸ عیار باید فقط https://api.tgju.org باشد.")
        self.session = session or requests.Session()
        self.timeout = float(timeout)
        self.url = url
        self.retries = max(0, int(retries))
        self.backoff = max(0.0, float(backoff))

    def fetch_daily(self) -> list[Candle]:
        """Download and parse the daily gold-18 history from TGJU."""
        last_error: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                return self._fetch_once()
            except Gold18DataError:
                raise
            except (requests.RequestException, Gold18NetworkError) as exc:
                last_error = exc
                if attempt < self.retries:
                    time.sleep(self.backoff * (2**attempt))
        if isinstance(last_error, Gold18NetworkError):
            raise last_error
        raise Gold18NetworkError(
            "اتصال به TGJU (api.tgju.org) برقرار نشد. اتصال شبکه را بررسی کنید."
        )

    def _fetch_once(self) -> list[Candle]:
        try:
            response = self.session.get(
                self.url,
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException as exc:
            raise Gold18NetworkError(f"خطای شبکه در اتصال به TGJU: {exc}") from exc
        try:
            status = int(getattr(response, "status_code", 0) or 0)
            if status != 200:
                raise Gold18NetworkError(f"TGJU پاسخ نامعتبر {status} داد.")
            raw = _read_limited(response, MAX_RESPONSE_BYTES)
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # pragma: no cover - best effort
                    pass
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise Gold18DataError("پاسخ TGJU JSON معتبر نبود.") from exc
        return parse_summary_payload(payload)
