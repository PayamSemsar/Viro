"""Minimal, defensive TSETMC CDN client.

Security notes
--------------
* The only host this module ever contacts is ``cdn.tsetmc.com`` over HTTPS.
  URLs are built from a fixed base and validated path segments; redirects are
  disabled so a response can never point the client to another host.
* Responses are read with a hard size limit, decoded as UTF-8 JSON only and
  validated before use. Nothing from the response is ever executed.
* Every request has a connect/read timeout and a small retry with backoff.
* Malformed rows are skipped; bad responses raise ``DataError``.
"""

from __future__ import annotations

import json
import re
import socket
import time
from datetime import date, datetime
from typing import Any, Optional
from urllib.parse import quote, urlencode, urlparse

import requests

from ..models import Candle
from ..textfmt import normalize_fa

BASE_HOST = "cdn.tsetmc.com"
BASE_URL = f"https://{BASE_HOST}/api/"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024  # 16 MB
_PATH_RE = re.compile(r"^[A-Za-z0-9_\-.%/]+$")
_INS_RE = re.compile(r"^\d{6,24}$")

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Viro/1.0",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.5",
}


class TsetmcError(Exception):
    """Base class for TSETMC client errors (messages are Persian for the UI)."""


class NetworkError(TsetmcError):
    """Timeout, connection failure or non-200 status."""


class DataError(TsetmcError):
    """The server answered, but the payload is malformed or too large."""


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
def to_float(value: Any) -> float:
    """Best-effort numeric conversion. Returns 0.0 for invalid/negative/NaN values."""
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 0.0
    if f != f or f in (float("inf"), float("-inf")) or f < 0:
        return 0.0
    return f


def to_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def parse_deven(value: Any) -> Optional[str]:
    """Convert TSETMC dEven (YYYYMMDD int/str) to ISO date string or None."""
    try:
        text = str(int(value))
    except (TypeError, ValueError, OverflowError):
        return None
    if len(text) != 8 or not text.isdigit():
        return None
    try:
        d = datetime.strptime(text, "%Y%m%d").date()
    except ValueError:
        return None
    if d.year < 2000 or d.year > 2100:
        return None
    return d.isoformat()


def deven_to_int(iso_date: str) -> int:
    return int(iso_date.replace("-", ""))


def parse_heven(value: Any) -> str:
    """Convert TSETMC hEven (HHMMSS int) to 'HH:MM' string."""
    n = to_int(value, -1)
    if n < 0:
        return ""
    hh = n // 10000
    mm = (n // 100) % 100
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return ""


def _unwrap(data: Any, *keys: str) -> Any:
    """Return the value of the first matching key (case-insensitive)."""
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return None
    lower = {str(k).lower(): v for k, v in data.items()}
    for key in keys:
        if key.lower() in lower:
            return lower[key.lower()]
    if len(data) == 1:
        return next(iter(data.values()))
    return None


def _rows(data: Any, *keys: str) -> list[dict]:
    value = _unwrap(data, *keys)
    if isinstance(value, dict):
        # Some endpoints nest the list one level deeper.
        for key in keys:
            inner = _unwrap(value, key)
            if isinstance(inner, list):
                return [r for r in inner if isinstance(r, dict)]
        return [value]
    if isinstance(value, list):
        return [r for r in value if isinstance(r, dict)]
    return []


def validate_ins_code(ins_code: Any) -> str:
    text = str(ins_code or "").strip()
    if not _INS_RE.fullmatch(text):
        raise ValueError("کد نماد (insCode) نامعتبر است.")
    return text


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #
class TsetmcClient:
    def __init__(
        self,
        timeout: float = 15.0,
        retries: int = 2,
        backoff: float = 0.8,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.timeout = float(timeout)
        self.retries = max(0, int(retries))
        self.backoff = max(0.0, float(backoff))
        self.session = session or requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)

    def ping(self) -> bool:
        """Quick TCP reachability check of the TSETMC CDN host (no HTTP request)."""
        try:
            with socket.create_connection((BASE_HOST, 443), timeout=min(5.0, max(1.0, self.timeout))):
                return True
        except OSError:
            return False

    # -- transport ------------------------------------------------------- #
    def build_url(self, path: str, params: Optional[dict] = None) -> str:
        if not isinstance(path, str) or path.startswith(("/", "\\")) or "\\" in path:
            raise ValueError("مسیر درخواست نامعتبر است.")
        clean = path
        if not clean or ".." in clean or not _PATH_RE.fullmatch(clean):
            raise ValueError("مسیر درخواست نامعتبر است.")
        url = BASE_URL + clean
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != BASE_HOST:
            raise ValueError("اتصال فقط به TSETMC مجاز است.")
        if params:
            url = f"{url}?{urlencode(params)}"
        return url

    def _get_json(self, path: str, params: Optional[dict] = None) -> Any:
        url = self.build_url(path, params)
        last_error: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                return self._request_once(url)
            except (NetworkError, DataError) as exc:
                last_error = exc
                if attempt < self.retries and self.backoff > 0:
                    time.sleep(self.backoff * (2 ** attempt))
        if isinstance(last_error, DataError):
            raise last_error
        raise NetworkError(f"اتصال به TSETMC برقرار نشد: {last_error or 'خطای نامشخص'}")

    def _request_once(self, url: str) -> Any:
        try:
            resp = self.session.get(
                url,
                timeout=(min(5.0, self.timeout), self.timeout),
                allow_redirects=False,
                stream=True,
            )
        except requests.Timeout as exc:
            raise NetworkError("پاسخ TSETMC در زمان مجاز دریافت نشد (timeout).") from exc
        except requests.RequestException as exc:
            raise NetworkError(f"خطای شبکه در اتصال به TSETMC: {type(exc).__name__}") from exc

        try:
            status = resp.status_code
            if status != 200:
                raise NetworkError(f"TSETMC کد وضعیت {status} برگرداند.")
            length = resp.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > MAX_RESPONSE_BYTES:
                raise DataError("حجم پاسخ TSETMC بیش از حد مجاز است.")
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise DataError("حجم پاسخ TSETMC بیش از حد مجاز است.")
                chunks.append(chunk)
            raw = b"".join(chunks)
        except requests.RequestException as exc:
            raise NetworkError(f"خطا در خواندن پاسخ TSETMC: {type(exc).__name__}") from exc
        finally:
            resp.close()

        if not raw:
            raise DataError("پاسخ خالی از TSETMC دریافت شد.")
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise DataError("پاسخ TSETMC ساختار JSON معتبر ندارد.") from exc
        if not isinstance(data, (dict, list)):
            raise DataError("نوع داده پاسخ TSETMC غیرمنتظره است.")
        return data

    # -- endpoints ------------------------------------------------------- #
    def search(self, query: str, limit: int = 25) -> list[dict]:
        """Search TSETMC instruments by Persian or Latin name."""
        q = (query or "").strip()
        if not q or len(q) > 60:
            raise ValueError("عبارت جستجو نامعتبر است.")
        data = self._get_json("Instrument/GetInstrumentSearch/" + quote(q, safe=""))
        out: list[dict] = []
        for row in _rows(data, "instrumentSearch"):
            ins = str(row.get("insCode") or "").strip()
            if not ins.isdigit():
                continue
            symbol_raw = str(row.get("lVal18AFC") or "").strip()
            name_raw = str(row.get("lVal30") or "").strip()
            out.append(
                {
                    "ins_code": ins,
                    "symbol": normalize_fa(symbol_raw),
                    "raw_symbol": symbol_raw,
                    "name": normalize_fa(name_raw),
                    "raw_name": name_raw,
                    "flow": to_int(row.get("flow")),
                    "flow_title": str(row.get("flowTitle") or ""),
                }
            )
            if len(out) >= limit:
                break
        return out

    def daily_candles(self, ins_code: str, n: int = 0) -> list[Candle]:
        """Daily closing prices, oldest first. n=0 returns the whole history."""
        ins = validate_ins_code(ins_code)
        n = max(0, to_int(n, 0))
        data = self._get_json(f"ClosingPrice/GetClosingPriceDailyList/{ins}/{n}")
        candles: dict[str, Candle] = {}
        for row in _rows(data, "closingPriceDaily"):
            iso = parse_deven(row.get("dEven"))
            if iso is None:
                continue
            close = to_float(row.get("pClosing"))
            last = to_float(row.get("pDrCotVal"))
            open_ = to_float(row.get("priceFirst"))
            high = to_float(row.get("priceMax"))
            low = to_float(row.get("priceMin"))
            yesterday = to_float(row.get("priceYesterday"))
            if close <= 0:
                close = last or yesterday
            if close <= 0:
                continue
            if high <= 0:
                high = max(open_, close, last, low)
            if low <= 0:
                nonzero = [v for v in (open_, close, last, high) if v > 0]
                low = min(nonzero) if nonzero else close
            if high < low:
                high, low = low, high
            candles[iso] = Candle(
                date=iso,
                open=open_ if open_ > 0 else close,
                high=high,
                low=low,
                close=close,
                last=last,
                yesterday=yesterday,
                volume=to_float(row.get("qTotTran5J")),
                value=to_float(row.get("qTotCap")),
                trades=to_float(row.get("zTotTran")),
            )
        return [candles[k] for k in sorted(candles)]

    def instrument_info(self, ins_code: str) -> dict:
        """Static instrument info; includes NAV for funds (0 means not available)."""
        ins = validate_ins_code(ins_code)
        data = self._get_json(f"Instrument/GetInstrumentInfo/{ins}")
        info = _unwrap(data, "instrumentInfo")
        if not isinstance(info, dict):
            return {}
        nav = to_float(info.get("nav"))
        return {
            "ins_code": ins,
            "symbol": str(info.get("lVal18AFC") or ""),
            "name": str(info.get("lVal30") or ""),
            "nav": nav if nav > 0 else None,
            "etf_issued_unit": to_float(info.get("etfIssuedUnit")),
            "etf_unit_deven": to_int(info.get("etfUnitDeven")),
        }

    def etf_nav_fallback(self, ins_code: str) -> Optional[dict]:
        """Redemption/subscription prices as an approximate NAV fallback."""
        ins = validate_ins_code(ins_code)
        data = self._get_json(f"Fund/GetETFByInsCode/{ins}")
        etf = _unwrap(data, "etf")
        if not isinstance(etf, dict):
            return None
        for key in ("pRedTran", "pSubTran", "iClose"):
            value = to_float(etf.get(key))
            if value > 0:
                return {
                    "nav": value,
                    "source": f"etf:{key}",
                    "deven": parse_deven(etf.get("deven")),
                    "time": parse_heven(etf.get("hEven")),
                }
        return None

    def quote(self, ins_code: str) -> dict:
        """Latest price snapshot (last price, closing price, volume)."""
        ins = validate_ins_code(ins_code)
        data = self._get_json(f"ClosingPrice/GetClosingPriceInfo/{ins}")
        info = _unwrap(data, "closingPriceInfo")
        if not isinstance(info, dict):
            return {}
        last = to_float(info.get("pDrCotVal"))
        close = to_float(info.get("pClosing"))
        if close <= 0:
            close = last
        return {
            "ins_code": ins,
            "last": last,
            "close": close,
            "yesterday": to_float(info.get("priceYesterday")),
            "open": to_float(info.get("priceFirst")),
            "high": to_float(info.get("priceMax")),
            "low": to_float(info.get("priceMin")),
            "volume": to_float(info.get("qTotTran5J")),
            "value": to_float(info.get("qTotCap")),
            "trades": to_float(info.get("zTotTran")),
            "date": parse_deven(info.get("dEven")) or "",
            "time": parse_heven(info.get("hEven")),
        }

    def intraday(self, ins_code: str, day: str) -> list[dict]:
        """Best-effort intraday bars for one day (ISO date string). Returns [] if unavailable."""
        ins = validate_ins_code(ins_code)
        try:
            d = date.fromisoformat(day)
        except (TypeError, ValueError) as exc:
            raise ValueError("تاریخ نامعتبر است.") from exc
        date_int = int(d.strftime("%Y%m%d"))
        data = self._get_json(f"ClosingPrice/GetClosingPriceHistory/{ins}/{date_int}")
        bars: list[dict] = []
        for row in _rows(data, "closingPriceHistory"):
            hhmm = parse_heven(row.get("hEven"))
            if not hhmm:
                continue
            price = to_float(row.get("pDrCotVal")) or to_float(row.get("pClosing"))
            volume = to_float(row.get("qTotTran5J"))
            bars.append({"date": day, "time": hhmm, "price": price, "volume": volume})
        bars.sort(key=lambda b: b["time"])
        return bars
