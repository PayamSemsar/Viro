"""Smoke tests for the Qt UI (offscreen). Skipped when Qt cannot load."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

QtWidgets = pytest.importorskip("PySide6.QtWidgets", reason="PySide6 / system Qt libraries are not available")
QtCore = pytest.importorskip("PySide6.QtCore")

from conftest import candles_from_closes, wave_closes  # noqa: E402
from viro.backtest import BacktestConfig  # noqa: E402
from viro.config import AppPaths, Settings  # noqa: E402
from viro.data.funds import GOLD_FUNDS  # noqa: E402
from viro.data.service import MarketService  # noqa: E402
from viro.data.storage import Storage  # noqa: E402
from viro.data.tsetmc import NetworkError  # noqa: E402
from viro.market_hours import TEHRAN_TZ  # noqa: E402
from viro.textfmt import normalize_fa  # noqa: E402
from viro.ui.theme import apply_theme  # noqa: E402
from viro.ui.workers import BacktestWorker  # noqa: E402

from datetime import datetime  # noqa: E402

AIYAR_INS = "34144395039913456"
TALA_INS = "46700660505281784"


class FakeClient:
    def __init__(self):
        self.candles = {
            AIYAR_INS: candles_from_closes(wave_closes(200)),
            TALA_INS: candles_from_closes(wave_closes(200, base=20_000.0)),
        }

    def ping(self):
        return True

    def search(self, query):
        symbol = normalize_fa(query)
        ins = {"عیار": AIYAR_INS, "طلا": TALA_INS}.get(symbol, "")
        if not ins:
            for sym, _l, _n, hint in GOLD_FUNDS:
                if normalize_fa(sym) == symbol:
                    ins = hint or "1" + str(abs(hash(sym)) % 10**14 + 10**13)
                    break
        return [{"ins_code": ins, "symbol": symbol, "raw_symbol": query, "name": f"صندوق {query}", "flow": 4, "flow_title": "بورس کالا"}]

    def daily_candles(self, ins_code, n=0):
        bars = self.candles.get(ins_code, [])
        return bars[-n:] if n and n > 0 else bars

    def instrument_info(self, ins_code):
        return {"ins_code": ins_code, "nav": 9500.0}

    def etf_nav_fallback(self, ins_code):
        return None


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_theme(app)
    return app


@pytest.fixture
def window(qapp, tmp_path):
    from viro.ui.app import MainWindow

    paths = AppPaths.create(tmp_path / "data")
    settings = Settings().sanitize()
    settings.auto_refresh = False
    storage = Storage(paths.db_path)
    service = MarketService(FakeClient(), storage, settings)
    service.seed_catalog()
    service.resolve_pending()
    service.refresh_all(now=datetime(2026, 12, 20, 10, 0, tzinfo=TEHRAN_TZ))
    win = MainWindow(service, paths, settings, start_timers=False)
    qapp.processEvents()
    yield win
    win.close()
    qapp.processEvents()


def test_window_builds_with_fund_table_and_signal(window):
    assert window.table.rowCount() == len(GOLD_FUNDS)
    assert 25 <= window.bt_symbol.count() <= 40
    # The first fund with data gets selected automatically.
    assert window.current_symbol in {"عیار", "طلا"}
    assert window.badge.text() in {"خرید", "فروش", "نگه دار"}
    assert window.reasons_list.toPlainText().count("•") == 11
    assert window.lbl_price.text() != "—"
    assert window.lbl_conf.text().endswith("٪")
    assert window.lbl_summary.text()
    assert "صندوق" in window.lbl_funds_count.text()
    # market badge shows a Persian state
    assert "بازار" in window.market_badge.text()


def test_signal_colors_follow_action(window):
    # Force each action and check the badge style name and text.
    from viro.signals import SignalEngine

    candles = window.service.storage.get_candles(AIYAR_INS)
    result = SignalEngine().analyze(candles, symbol="عیار", ins_code=AIYAR_INS, nav=9500.0)
    window._display_signal(result)
    expected_name = {"BUY": "SignalBuy", "SELL": "SignalSell", "HOLD": "SignalHold"}[result.action]
    assert window.badge.objectName() == expected_name
    assert window.badge.text() == result.action_fa
    assert "%" not in window.lbl_conf.text() and "٪" in window.lbl_conf.text()


def test_selecting_other_fund_updates_chart_and_signal(window):
    window._select_symbol("طلا")
    assert window.current_symbol == "طلا"
    assert "طلا" in window.lbl_chart_title.text()
    assert window.reasons_list.toPlainText().count("•") == 11


def test_settings_save_roundtrip(window, qapp):
    window.spin_buy.setValue(0.30)
    window.spin_sell.setValue(-0.28)
    window.spin_interval.setValue(120)
    window.weight_spins["nav"].setValue(0.50)
    window.save_settings()
    qapp.processEvents()
    assert window.settings.buy_threshold == pytest.approx(0.30)
    assert window.settings.sell_threshold == pytest.approx(-0.28)
    assert window.settings.refresh_interval_sec == 120
    assert window._refresh_timer.interval() == 120_000
    assert abs(sum(window.settings.weights.values()) - 1.0) < 1e-9
    loaded = Settings.load(window.paths.settings_path)
    assert loaded.buy_threshold == pytest.approx(0.30)
    assert loaded.weights["nav"] > 0.3
    assert "ذخیره شد" in window.lbl_settings_msg.text()


def test_backtest_worker_and_result_display(window, qapp):
    from viro.ui.app import MainWindow  # noqa: F401  (ensures module loaded)

    fund = window.service.storage.get_fund("عیار")
    cfg = BacktestConfig(warmup_bars=60)
    worker = BacktestWorker(window.service, fund, 200, False, cfg=cfg)
    received = []
    worker.finished_ok.connect(lambda r, t: received.append((r, t)))
    worker.start()
    assert worker.wait(20000)
    qapp.processEvents()
    assert received, "BacktestWorker did not emit a result"
    result, table = received[0]
    assert table is None
    window._on_backtest_done(result, table)
    qapp.processEvents()
    assert window.bt_metrics["trades"].text() != "—"
    assert "٪" in window.bt_metrics["ret"].text()
    assert window.bt_trades.rowCount() == result.num_trades
    assert window.bt_verdict.text()


def test_signal_change_notification(window):
    from viro.signals import SignalEngine

    candles = window.service.storage.get_candles(AIYAR_INS)
    result = SignalEngine().analyze(candles, symbol="عیار", ins_code=AIYAR_INS, nav=9500.0)
    old_action = "SELL" if result.action != "SELL" else "BUY"
    emitted = []
    window.notification_emitted.connect(lambda title, text: emitted.append((title, text)))
    window._notify_change("عیار", old_action, result)
    assert emitted and "عیار" in emitted[0][1] and result.action_fa in emitted[0][1]
    assert window.notifications_log


def test_refresh_failure_is_reported(window, qapp):
    sent = []
    window.notification_emitted.connect(lambda t, x: sent.append((t, x)))
    previous = window.quotes_cache
    window._on_refresh_failed("اتصال به TSETMC برقرار نشد.")
    assert "TSETMC" in window.statusBar().currentMessage()
    assert window.btn_refresh.isEnabled()
    # full refresh payload with one changed action triggers a notification
    from viro.signals import SignalEngine

    candles = window.service.storage.get_candles(AIYAR_INS)
    result = SignalEngine().analyze(candles, symbol="عیار", ins_code=AIYAR_INS, nav=9500.0)
    window.quotes_cache = [
        q.__class__(**{**q.__dict__, "action": "HOLD" if result.action != "HOLD" else "BUY"}) for q in previous
    ]
    window._on_refresh_done(
        {
            "single": False,
            "summary": {"ok": len(GOLD_FUNDS), "total": len(GOLD_FUNDS), "errors": {}, "signals": {"عیار": result}},
        }
    )
    qapp.processEvents()
    assert any("عیار" in text for _, text in window.notifications_log)
