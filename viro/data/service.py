"""High-level market service: resolve funds, sync data, compute signals, run backtests."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Callable, Optional

from ..backtest import BacktestConfig, BacktestResult, run_backtest, tune_thresholds
from ..config import Settings
from ..forecast import forecast_direction
from ..indicators import nav_bubble
from ..market_hours import MarketState, get_market_state, tehran_now
from ..models import Fund, FundQuote, Gold18Quote, SignalResult
from ..scheduled_signals import Slot, build_signal_record, current_slot, next_slot
from ..signals import SignalEngine
from ..simple_view import signal_reasons_fa
from ..textfmt import fa_digits, normalize_fa
from .funds import catalog_rows
from .gold18 import (
    GOLD18_KEY,
    GOLD18_SOURCE,
    GOLD18_SYMBOL,
    Gold18Client,
    Gold18Error,
)
from .signal_history import HISTORY_FILENAME, MAX_SAVED_SIGNALS, SignalHistory
from .storage import Storage
from .tsetmc import NetworkError, TsetmcClient, TsetmcError

ProgressFn = Optional[Callable[[int, int, Fund], None]]
ANALYSIS_BARS = 260  # max history passed to the signal engine


class MarketService:
    def __init__(
        self,
        client: TsetmcClient,
        storage: Storage,
        settings: Settings,
        gold_client: Optional[Gold18Client] = None,
        history_path: Optional[object] = None,
    ) -> None:
        self.client = client
        self.storage = storage
        self.settings = settings
        self.gold_client = gold_client or Gold18Client()
        # The last saved signals live in a small JSON file next to viro.db, so
        # they survive closing and reopening the app on Linux and Windows.
        if history_path is None:
            history_path = storage.db_path.parent / HISTORY_FILENAME
        self.signal_history = SignalHistory(history_path, max_items=MAX_SAVED_SIGNALS)
        if not self.signal_history.path.exists():
            seed = storage.list_scheduled_signals(GOLD18_KEY, limit=MAX_SAVED_SIGNALS)
            if seed:
                self.signal_history.save(seed)

    # ------------------------------------------------------------------ #
    # Catalog and resolution
    # ------------------------------------------------------------------ #
    def seed_catalog(self) -> list[Fund]:
        """Insert catalog funds that are not in the database yet."""
        existing = {f.symbol for f in self.storage.list_funds()}
        for row in catalog_rows():
            if row["symbol"] in existing:
                continue
            self.storage.upsert_fund(
                symbol=row["symbol"],
                ins_code=None,
                name=row["name"],
                latin_symbol=row["latin_symbol"],
                resolved=False,
                catalog_order=row["catalog_order"],
            )
        return self.storage.list_funds()

    def resolve_pending(self, progress: ProgressFn = None) -> list[str]:
        """Resolve insCodes for catalog funds via TSETMC search. Returns error messages."""
        errors: list[str] = []
        pending = [f for f in self.storage.list_funds() if not f.resolved]
        total = len(pending)
        for idx, fund in enumerate(pending):
            if progress:
                progress(idx, total, fund)
            try:
                self._resolve_one(fund)
            except NetworkError as exc:
                # No point in asking 26 more times when the network is down.
                errors.append(f"{exc}")
                break
            except (TsetmcError, ValueError) as exc:
                errors.append(f"{fund.symbol}: {exc}")
            time.sleep(0.05)
        return errors

    def _resolve_one(self, fund: Fund) -> Fund:
        hint = next((r["hint_ins_code"] for r in catalog_rows() if r["symbol"] == fund.symbol), "")
        target = normalize_fa(fund.symbol)
        results = self.client.search(fund.symbol)
        match = None
        for cand in results:
            if cand["symbol"] == target:
                match = cand
                break
        if match is None:
            # Fallback: exact match on the Latin ticker, then on full name.
            latin = fund.latin_symbol.strip().lower()
            for cand in results:
                if latin and cand["raw_symbol"].strip().lower() == latin:
                    match = cand
                    break
        if match is None:
            full = normalize_fa(fund.name)
            for cand in results:
                if cand["name"] == full:
                    match = cand
                    break
        ins_code = match["ins_code"] if match else hint
        if not ins_code or not ins_code.isdigit():
            raise TsetmcError("نماد در جستجوی TSETMC پیدا نشد.")
        order = next((r["catalog_order"] for r in catalog_rows() if r["symbol"] == fund.symbol), 0)
        self.storage.upsert_fund(
            symbol=fund.symbol,
            ins_code=ins_code,
            name=fund.name,
            latin_symbol=fund.latin_symbol,
            resolved=True,
            catalog_order=order,
        )
        return Fund(ins_code=ins_code, symbol=fund.symbol, name=fund.name, latin_symbol=fund.latin_symbol, resolved=True)

    def resolved_funds(self) -> list[Fund]:
        return [f for f in self.storage.list_funds() if f.resolved]

    # ------------------------------------------------------------------ #
    # Market state
    # ------------------------------------------------------------------ #
    def market_state(self, now: Optional[datetime] = None) -> MarketState:
        return get_market_state(now, self.settings.holidays)

    # ------------------------------------------------------------------ #
    # Data sync
    # ------------------------------------------------------------------ #
    def sync_fund(self, fund: Fund, full: bool = False, fetch_nav: bool = True) -> dict:
        """Fetch daily candles (and NAV) for one fund and store them."""
        if not fund.resolved or not fund.ins_code:
            raise TsetmcError(f"کد نماد «{fund.symbol}» هنوز مشخص نشده است.")
        ins = fund.ins_code
        n = 0 if full else min(30, max(60, self.settings.history_days))
        candles = self.client.daily_candles(ins, n)
        added = self.storage.upsert_candles(ins, candles)
        last_date = candles[-1].date if candles else (self.storage.latest_candles(ins, 1)[0].date if self.storage.candle_count(ins) else "")

        nav_value: Optional[float] = None
        nav_source = ""
        nav_error: Optional[str] = None
        if fetch_nav:
            try:
                info = self.client.instrument_info(ins)
                nav_value = info.get("nav")
                nav_source = "instrument_info"
                if not nav_value:
                    fallback = self.client.etf_nav_fallback(ins)
                    if fallback:
                        nav_value = fallback["nav"]
                        nav_source = fallback["source"]
                if nav_value:
                    nav_day = last_date or tehran_now().date().isoformat()
                    self.storage.save_nav(ins, nav_day, nav_value, nav_source)
            except TsetmcError as exc:
                nav_error = str(exc)
        return {"candles": added, "last_date": last_date, "nav": nav_value, "nav_error": nav_error}

    def refresh_fund(
        self, fund: Fund, full: bool = False, now: Optional[datetime] = None, with_signal: bool = True
    ) -> tuple[Optional[SignalResult], Optional[str]]:
        try:
            self.sync_fund(fund, full=full)
            if not with_signal:
                return None, None
            return self.compute_signal(fund, now=now), None
        except TsetmcError as exc:
            return None, str(exc)

    def refresh_all(
        self,
        progress: ProgressFn = None,
        full: bool = False,
        now: Optional[datetime] = None,
        with_signal: bool = True,
    ) -> dict:
        """Refresh every resolved fund. Network errors are collected per fund."""
        self.seed_catalog()
        if any(not f.resolved for f in self.storage.list_funds()):
            self.resolve_pending()
        funds = self.resolved_funds()
        errors: dict[str, str] = {}
        signals: dict[str, SignalResult] = {}
        total = len(funds)
        consecutive_network_errors = 0
        for idx, fund in enumerate(funds):
            if progress:
                progress(idx, total, fund)
            try:
                self.sync_fund(fund, full=full)
                result = self.compute_signal(fund, now=now) if with_signal else None
                if result is not None:
                    signals[fund.symbol] = result
                consecutive_network_errors = 0
            except NetworkError as exc:
                errors[fund.symbol] = str(exc)
                consecutive_network_errors += 1
                if consecutive_network_errors >= 3:
                    for rest in funds[idx + 1 :]:
                        errors[rest.symbol] = "به دلیل قطع اتصال، به‌روزرسانی متوقف شد."
                    break
                continue
            except TsetmcError as exc:
                errors[fund.symbol] = str(exc)
                continue
            time.sleep(0.08)
        if progress:
            progress(total, total, funds[-1] if funds else Fund("", "", ""))
        self.storage.set_meta("last_refresh", tehran_now(now).isoformat(timespec="seconds"))
        return {"ok": total - len(errors), "total": total, "errors": errors, "signals": signals}

    # ------------------------------------------------------------------ #
    # Signals
    # ------------------------------------------------------------------ #
    def engine(self) -> SignalEngine:
        return SignalEngine(
            weights=self.settings.weights,
            buy_threshold=self.settings.buy_threshold,
            sell_threshold=self.settings.sell_threshold,
        )

    def compute_signal(self, fund: Fund, now: Optional[datetime] = None, save: bool = True) -> SignalResult:
        state = self.market_state(now)
        bars = self.storage.get_candles(fund.ins_code, limit=ANALYSIS_BARS)
        nav = self.storage.latest_nav(fund.ins_code)
        result = self.engine().analyze(
            bars,
            symbol=fund.symbol,
            ins_code=fund.ins_code,
            nav=nav,
            market_open=state.is_open,
            now=now,
            market_note_fa=state.note_fa,
        )
        if save and bars:
            self.storage.save_signal(result)
        return result

    # ------------------------------------------------------------------ #
    # Quotes for the fund table
    # ------------------------------------------------------------------ #
    def quotes(self) -> list[FundQuote]:
        out: list[FundQuote] = []
        refreshed = self.storage.get_meta("last_refresh", "")
        for fund in self.storage.list_funds():
            if not fund.resolved or not fund.ins_code:
                out.append(
                    FundQuote(
                        ins_code="",
                        symbol=fund.symbol,
                        name=fund.name,
                        error="کد نماد هنوز مشخص نشده است",
                    )
                )
                continue
            bars = self.storage.get_candles(fund.ins_code, limit=2)
            nav = self.storage.latest_nav(fund.ins_code)
            sig = self.storage.get_last_signal(fund.ins_code)
            if not bars:
                out.append(
                    FundQuote(
                        ins_code=fund.ins_code,
                        symbol=fund.symbol,
                        name=fund.name,
                        date="",
                        updated_at=refreshed,
                        action=sig.get("action") if sig else None,
                        score=sig.get("score") if sig else None,
                        confidence=sig.get("confidence") if sig else None,
                        error="داده‌ای ذخیره نشده است",
                    )
                )
                continue
            last = bars[-1]
            prev_close = bars[-2].close if len(bars) >= 2 else last.yesterday
            change_pct = ((last.close - prev_close) / prev_close * 100.0) if prev_close > 0 else None
            out.append(
                FundQuote(
                    ins_code=fund.ins_code,
                    symbol=fund.symbol,
                    name=fund.name,
                    price=last.close,
                    close=last.close,
                    change_pct=change_pct,
                    nav=nav,
                    bubble_pct=nav_bubble(last.close, nav),
                    volume=last.volume,
                    value=last.value,
                    date=last.date,
                    updated_at=refreshed,
                    action=sig.get("action") if sig else None,
                    score=sig.get("score") if sig else None,
                    confidence=sig.get("confidence") if sig else None,
                )
            )
        return out

    # ------------------------------------------------------------------ #
    # 18-karat gold (TGJU) — price, signal and estimate
    # ------------------------------------------------------------------ #
    GOLD18_AUTO_REFRESH_SEC = 300  # auto refresh fetches TGJU at most every 5 minutes
    GOLD18_MIN_BARS = 66  # 60 warm-up bars + 6 bars to test the next day's open

    def sync_gold18(
        self,
        force: bool = True,
        now: Optional[datetime] = None,
        min_interval_sec: int = GOLD18_AUTO_REFRESH_SEC,
    ) -> dict:
        """Fetch the gold-18 daily history from TGJU, store it and recompute its signal.

        Returns a small summary dict; errors are reported by message and never
        overwrite stored candles.
        """
        current = tehran_now(now)
        last_fetch = self.storage.get_meta("gold18_fetched_at", "")
        cached = self.gold18_quote()
        if not force and last_fetch:
            try:
                age = (current - datetime.fromisoformat(last_fetch)).total_seconds()
            except ValueError:
                age = None
            if age is not None and 0 <= age < max(0, int(min_interval_sec)):
                return {
                    "ok": True,
                    "skipped": True,
                    "error": None,
                    "candles": 0,
                    "last_date": cached.date,
                    "price": cached.price,
                }
        try:
            candles = self.gold_client.fetch_daily()
        except Gold18Error as exc:
            message = str(exc)
            self.storage.set_meta("gold18_last_error", message)
            return {
                "ok": False,
                "skipped": False,
                "error": message,
                "candles": 0,
                "last_date": cached.date,
                "price": cached.price,
            }
        added = self.storage.upsert_candles(GOLD18_KEY, candles)
        self.storage.set_meta("gold18_fetched_at", current.isoformat(timespec="seconds"))
        self.storage.set_meta("gold18_last_error", "")
        self.storage.set_meta("gold18_last_date", candles[-1].date)
        self.compute_gold18_signal(now=now, save=True)
        return {
            "ok": True,
            "skipped": False,
            "error": None,
            "candles": added,
            "last_date": candles[-1].date,
            "price": candles[-1].close,
        }

    def gold18_quote(self) -> Gold18Quote:
        """Latest stored 18-karat gold price (rials per gram) and its metadata."""
        fetched_at = self.storage.get_meta("gold18_fetched_at", "")
        last_error = self.storage.get_meta("gold18_last_error", "") or None
        bars = self.storage.get_candles(GOLD18_KEY, limit=2)
        if not bars:
            return Gold18Quote(
                fetched_at=fetched_at,
                source=GOLD18_SOURCE,
                error=last_error or "قیمت طلای ۱۸ عیار هنوز دریافت نشده است؛ «به‌روزرسانی» را بزنید.",
            )
        last = bars[-1]
        prev_close = bars[-2].close if len(bars) >= 2 else 0.0
        change_abs = (last.close - prev_close) if prev_close > 0 else 0.0
        change_pct = ((last.close - prev_close) / prev_close * 100.0) if prev_close > 0 else None
        return Gold18Quote(
            price=last.close,
            open=last.open,
            high=last.high,
            low=last.low,
            change_abs=change_abs,
            change_pct=change_pct,
            date=last.date,
            fetched_at=fetched_at,
            source=GOLD18_SOURCE,
            error=last_error,
        )

    def compute_gold18_signal(
        self, now: Optional[datetime] = None, save: bool = True
    ) -> SignalResult:
        """Run the same signal engine on the 18-karat gold price series."""
        bars = self.storage.get_candles(GOLD18_KEY, limit=ANALYSIS_BARS)
        result = self.engine().analyze(
            bars,
            symbol=GOLD18_SYMBOL,
            ins_code=GOLD18_KEY,
            nav=None,
            market_open=True,
            now=now,
        )
        if save and bars:
            self.storage.save_signal(result)
        return result

    # ------------------------------------------------------------------ #
    # Scheduled signals: three fixed slots per day (09:00, 14:00, 19:00 Tehran)
    # ------------------------------------------------------------------ #
    def scheduled_signals(self, limit: Optional[int] = None) -> list[dict]:
        """Last saved 18-karat gold signals (at most 10), newest first.

        Read from the persistent history file ``signals_history.json``.
        """
        return self.signal_history.list(limit)

    def latest_scheduled_signal(self) -> Optional[dict]:
        items = self.signal_history.list(1)
        return items[0] if items else None

    def has_pending_slot(self, now: Optional[datetime] = None) -> bool:
        """True when the open time slot has no stored signal yet."""
        slot = current_slot(now)
        if slot is None:
            return False
        return self.storage.get_scheduled_signal(GOLD18_KEY, slot.day, slot.slot) is None

    def run_scheduled_signal(self, now: Optional[datetime] = None) -> dict:
        """Create the signal of the open time slot once, from real TGJU data.

        Returns a small summary dict:

        * ``created``  – True when a new signal was stored for (day, slot)
        * ``reason``   – ``created`` | ``exists`` | ``no_slot`` | ``no_data``
        * ``slot``     – the :class:`Slot` involved (None before 09:00)
        * ``fetched``  – True when TGJU was contacted in this call
        * ``summary``  – the ``sync_gold18`` summary of that fetch (or None)
        * ``stale``    – True when TGJU could not be reached and the last
                         stored real price was used (marked in the record)
        """
        t = tehran_now(now)
        slot = current_slot(t)
        if slot is None:
            return {"created": False, "reason": "no_slot", "slot": None, "fetched": False, "summary": None}
        if self.storage.get_scheduled_signal(GOLD18_KEY, slot.day, slot.slot) is not None:
            return {"created": False, "reason": "exists", "slot": slot, "fetched": False, "summary": None}

        summary = self.sync_gold18(force=True, now=t)
        stale = not bool(summary.get("ok"))
        bars = self.storage.get_candles(GOLD18_KEY, limit=ANALYSIS_BARS)
        if not bars or bars[-1].close <= 0:
            return {
                "created": False,
                "reason": "no_data",
                "slot": slot,
                "fetched": True,
                "summary": summary,
                "error": summary.get("error") or "قیمت طلای ۱۸ عیار در دسترس نیست.",
            }

        result = self.compute_gold18_signal(now=t, save=True)
        forecast = forecast_direction(bars)
        reasons = signal_reasons_fa(result)
        note_fa = ""
        if stale:
            note_fa = (
                f"دریافت قیمت لحظه‌ای TGJU ناموفق بود ({summary.get('error')})؛ "
                f"آخرین قیمت ذخیره‌شده مورخ {fa_digits(result.data_date)} استفاده شد."
            )
        record = build_signal_record(
            result,
            forecast,
            reasons,
            slot,
            computed_at=t,
            stale=stale,
            note_fa=note_fa,
        )
        created = self.storage.save_scheduled_signal(GOLD18_KEY, slot.day, slot.slot, record)
        if created:
            # Keep the last 10 signals in the history file (older ones removed).
            self.signal_history.add(record)
        return {
            "created": created,
            "reason": "created" if created else "exists",
            "slot": slot,
            "fetched": True,
            "summary": summary,
            "record": record,
            "stale": stale,
            "error": None,
        }

    def next_slot(self, now: Optional[datetime] = None) -> Slot:
        return next_slot(now)

    def gold18_estimate(
        self, horizon_days: int, cfg: Optional[BacktestConfig] = None
    ) -> tuple[Optional[BacktestResult], str]:
        """Historical backtest of the same signal on gold-18 data for one horizon.

        Returns ``(result, "")`` or ``(None, error_message)`` when the stored
        history is not enough. The result is a historical estimate, not a forecast.
        """
        horizon = int(horizon_days)
        bars = self.storage.get_candles(GOLD18_KEY)
        if not bars:
            return None, "داده تاریخی طلای ۱۸ عیار ذخیره نشده است."
        cfg = cfg or self.backtest_config()
        window = bars[-horizon:] if horizon > 0 else bars
        if len(window) < self.GOLD18_MIN_BARS:
            return None, (
                f"داده کافی برای بازه {fa_digits(horizon)} روزه موجود نیست "
                f"(فقط {fa_digits(len(window))} کندل ذخیره شده است؛ حداقل "
                f"{fa_digits(self.GOLD18_MIN_BARS)} کندل لازم است)."
            )
        try:
            result = run_backtest(
                window, symbol=GOLD18_SYMBOL, ins_code=GOLD18_KEY, cfg=cfg
            )
        except ValueError as exc:
            return None, f"داده کافی نیست: {exc}"
        return result, ""

    # ------------------------------------------------------------------ #
    # Backtest
    # ------------------------------------------------------------------ #
    def backtest_config(
        self,
        days: Optional[int] = None,
        buy_threshold: Optional[float] = None,
        sell_threshold: Optional[float] = None,
    ) -> BacktestConfig:
        return BacktestConfig(
            initial_capital=self.settings.initial_capital,
            fee_bps=self.settings.fee_bps,
            slippage_bps=self.settings.slippage_bps,
            buy_threshold=self.settings.buy_threshold if buy_threshold is None else float(buy_threshold),
            sell_threshold=self.settings.sell_threshold if sell_threshold is None else float(sell_threshold),
            weights=self.settings.normalized_weights(),
            warmup_bars=60,
        )

    def backtest_fund(
        self,
        fund: Fund,
        days: Optional[int] = None,
        tune: bool = False,
        ensure_data: bool = True,
        progress: Optional[Callable[[str], None]] = None,
        cfg: Optional[BacktestConfig] = None,
    ) -> tuple[BacktestResult, Optional[list[dict]]]:
        """Run backtest on stored real candles. Optionally tune thresholds on the same data."""
        days = int(days or self.settings.backtest_days)
        if cfg is None:
            cfg = self.backtest_config(days=days)
        need = cfg.warmup_bars + 6
        bars = self.storage.get_candles(fund.ins_code, limit=days)
        if ensure_data and len(bars) < min(days, 120):
            if progress:
                progress("در حال دریافت تاریخچه کامل از TSETMC…")
            self.sync_fund(fund, full=True)
            bars = self.storage.get_candles(fund.ins_code, limit=days)
        if len(bars) <= cfg.warmup_bars + 5:
            raise ValueError(
                f"داده کافی برای بک‌تست «{fund.symbol}» موجود نیست ({len(bars)} کندل). "
                "ابتدا داده را به‌روزرسانی کنید یا تعداد روزها را کاهش دهید."
            )
        if tune:
            if progress:
                progress("در حال آزمون آستانه‌های مختلف روی داده…")
            best, table = tune_thresholds(bars, symbol=fund.symbol, ins_code=fund.ins_code, cfg=cfg)
            best.verdict_fa += (
                " توجه: آستانه‌ها روی همین داده انتخاب شده‌اند (برازش درون‌نمونه) و ممکن است "
                "روی داده آینده عملکرد ضعیف‌تری داشته باشند."
            )
            return best, table
        if progress:
            progress("در حال محاسبه سیگنال‌های تاریخی…")
        result = run_backtest(bars, symbol=fund.symbol, ins_code=fund.ins_code, cfg=cfg)
        return result, None
