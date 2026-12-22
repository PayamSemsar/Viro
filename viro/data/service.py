"""High-level market service: resolve funds, sync data, compute signals, run backtests."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Callable, Optional

from ..backtest import BacktestConfig, BacktestResult, run_backtest, tune_thresholds
from ..config import Settings
from ..indicators import nav_bubble
from ..market_hours import MarketState, get_market_state, tehran_now
from ..models import Fund, FundQuote, SignalResult
from ..signals import SignalEngine
from ..textfmt import normalize_fa
from .funds import catalog_rows
from .storage import Storage
from .tsetmc import NetworkError, TsetmcClient, TsetmcError

ProgressFn = Optional[Callable[[int, int, Fund], None]]
ANALYSIS_BARS = 260  # max history passed to the signal engine


class MarketService:
    def __init__(self, client: TsetmcClient, storage: Storage, settings: Settings) -> None:
        self.client = client
        self.storage = storage
        self.settings = settings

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
