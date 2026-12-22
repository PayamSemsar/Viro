"""Background worker threads for network refresh and backtests."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QThread, Signal

from ..backtest import BacktestConfig
from ..data.service import MarketService
from ..models import Fund


class RefreshWorker(QThread):
    """Refresh all funds (or a single fund) without blocking the UI."""

    progress = Signal(int, int, str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, service: MarketService, full: bool = False, fund: Optional[Fund] = None, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.full = full
        self.fund = fund

    def run(self) -> None:  # noqa: D401
        try:
            client = self.service.client
            ping = getattr(client, "ping", None)
            if callable(ping) and not ping():
                self.failed.emit("اتصال به TSETMC برقرار نشد. اتصال شبکه یا فیلترشکن خود را بررسی کنید.")
                return
            if self.fund is not None:
                result, err = self.service.refresh_fund(self.fund, full=self.full)
                self.finished_ok.emit({"single": True, "symbol": self.fund.symbol, "result": result, "error": err})
                return
            summary = self.service.refresh_all(
                progress=lambda i, t, f: self.progress.emit(i, t, f.symbol), full=self.full
            )
            self.finished_ok.emit({"single": False, "summary": summary})
        except Exception as exc:  # keep the UI alive on unexpected errors
            self.failed.emit(f"خطای غیرمنتظره در به‌روزرسانی: {type(exc).__name__}: {exc}")


class BacktestWorker(QThread):
    """Run a backtest (optionally with threshold tuning) in the background."""

    progress = Signal(str)
    finished_ok = Signal(object, object)  # (BacktestResult, table | None)
    failed = Signal(str)

    def __init__(
        self,
        service: MarketService,
        fund: Fund,
        days: int,
        tune: bool,
        cfg: Optional[BacktestConfig] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.fund = fund
        self.days = days
        self.tune = tune
        self.cfg = cfg

    def run(self) -> None:
        try:
            result, table = self.service.backtest_fund(
                self.fund,
                days=self.days,
                tune=self.tune,
                cfg=self.cfg,
                progress=lambda msg: self.progress.emit(msg),
            )
            self.finished_ok.emit(result, table)
        except Exception as exc:
            self.failed.emit(str(exc))
