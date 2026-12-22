"""Render offscreen screenshots of the Viro window using SYNTHETIC DEMO data.

No network is used. The numbers come from deterministic sine-wave series, not
from TSETMC, so these images only verify layout and rendering.

Usage:  python scripts/ui_snapshot.py [output_dir]
"""

from __future__ import annotations

import math
import os
import sys
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from conftest import candles_from_closes  # noqa: E402
from viro.backtest import BacktestConfig  # noqa: E402
from viro.config import AppPaths, Settings  # noqa: E402
from viro.data.funds import GOLD_FUNDS  # noqa: E402
from viro.data.service import MarketService  # noqa: E402
from viro.data.storage import Storage  # noqa: E402
from viro.market_hours import TEHRAN_TZ  # noqa: E402
from viro.textfmt import normalize_fa  # noqa: E402


def demo_closes(n: int, base: float, phase: float) -> list[float]:
    return [
        base * (1.0 + 0.0011 * i + 0.055 * math.sin(i / 10.0 + phase) + 0.018 * math.sin(i / 3.1 + phase))
        for i in range(n)
    ]


class DemoClient:
    def __init__(self) -> None:
        self.candles = {}
        self.navs = {}
        for idx, (symbol, _latin, _name, hint) in enumerate(GOLD_FUNDS[:9]):
            ins = hint or f"9000000000000{idx:02d}"
            base = 9000.0 + idx * 1700.0
            bars = candles_from_closes(demo_closes(220, base, idx * 0.7))
            self.candles[ins] = bars
            self.navs[ins] = bars[-1].close * (0.9 + 0.04 * idx)

    def ping(self):
        return True

    def search(self, query):
        symbol = normalize_fa(query)
        ins = ""
        for i, (sym, _l, _n, hint) in enumerate(GOLD_FUNDS):
            if normalize_fa(sym) == symbol:
                ins = hint or f"9000000000000{i:02d}"
                break
        return [{"ins_code": ins, "symbol": symbol, "raw_symbol": query, "name": f"صندوق {query}", "flow": 4, "flow_title": "بورس کالا"}]

    def daily_candles(self, ins_code, n=0):
        bars = self.candles.get(ins_code, [])
        return bars[-n:] if n and n > 0 else bars

    def instrument_info(self, ins_code):
        return {"ins_code": ins_code, "nav": self.navs.get(ins_code, 0.0)}

    def etf_nav_fallback(self, ins_code):
        return None


def main() -> int:
    output_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "ui_snapshots"
    output_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtWidgets import QApplication

    from viro.ui.app import MainWindow
    from viro.ui.theme import apply_theme

    app = QApplication.instance() or QApplication(["viro-snapshot"])
    apply_theme(app)

    paths = AppPaths.create(output_dir / "_demo_data")
    settings = Settings().sanitize()
    settings.auto_refresh = False
    storage = Storage(paths.db_path)
    service = MarketService(DemoClient(), storage, settings)
    service.seed_catalog()
    service.resolve_pending()
    service.refresh_all(full=True, now=datetime(2026, 12, 20, 10, 0, tzinfo=TEHRAN_TZ))

    window = MainWindow(service, paths, settings, start_timers=False)
    window.resize(1360, 900)
    window.show()
    app.processEvents()
    window._select_symbol("عیار")
    app.processEvents()
    window.grab().save(str(output_dir / "01_market.png"))

    fund = storage.get_fund("عیار")
    result, table = service.backtest_fund(fund, days=200, ensure_data=False, cfg=BacktestConfig(warmup_bars=60))
    window.tabs.setCurrentIndex(1)
    window._on_backtest_done(result, table)
    app.processEvents()
    window.grab().save(str(output_dir / "02_backtest.png"))

    window.tabs.setCurrentIndex(2)
    app.processEvents()
    window.grab().save(str(output_dir / "03_settings.png"))

    window.close()
    print(f"snapshots written to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
