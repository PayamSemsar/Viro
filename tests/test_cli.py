"""Tests for the command line interface (offline, no network)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from conftest import candles_from_closes, wave_closes
from viro import cli
from viro.config import AppPaths, DataMigrationError, Settings
from viro.data.funds import GOLD_FUNDS
from viro.data.service import MarketService
from viro.data.storage import Storage
from viro.market_hours import TEHRAN_TZ
from viro.textfmt import normalize_fa

AIYAR_INS = "34144395039913456"
WAVE = candles_from_closes(wave_closes(200))


class DemoClient:
    """Fake TSETMC client that never touches the network."""

    def __init__(self, online: bool = False) -> None:
        self.online = online
        self.calls = 0

    def ping(self) -> bool:
        return self.online

    def search(self, query):
        self.calls += 1
        if not self.online:
            raise AssertionError("search must not be called when offline")
        symbol = normalize_fa(query)
        ins = ""
        for idx, (sym, _latin, _name, hint) in enumerate(GOLD_FUNDS):
            if normalize_fa(sym) == symbol:
                ins = hint or f"8800000000000{idx:02d}"
                break
        return [{"ins_code": ins, "symbol": symbol, "raw_symbol": query, "name": f"صندوق {query}", "flow": 4, "flow_title": ""}]

    def daily_candles(self, ins_code, n=0):
        self.calls += 1
        bars = WAVE if ins_code == AIYAR_INS else []
        return bars[-n:] if n and n > 0 else bars

    def instrument_info(self, ins_code):
        self.calls += 1
        return {"ins_code": ins_code, "nav": 9500.0}

    def etf_nav_fallback(self, ins_code):
        return None


def seed_demo_db(tmp_path: Path) -> AppPaths:
    paths = AppPaths.create(tmp_path)
    service = MarketService(DemoClient(online=True), Storage(paths.db_path), Settings().sanitize())
    service.seed_catalog()
    service.resolve_pending()
    fund = service.storage.get_fund("عیار")
    service.sync_fund(fund, full=True)
    service.compute_signal(fund, now=datetime(2026, 12, 20, 10, 0, tzinfo=TEHRAN_TZ))
    return paths


def test_status_command_on_empty_data_dir(tmp_path, capsys):
    code = cli.main(["status", "--data-dir", str(tmp_path / "empty")])
    out = capsys.readouterr().out
    assert code == 0
    assert "ویرو" in out
    assert "هنوز انجام نشده" in out
    assert "وضعیت بازار" in out


def test_refresh_fails_fast_when_tsetmc_unreachable(tmp_path, monkeypatch, capsys):
    paths = AppPaths.create(tmp_path)
    service = MarketService(DemoClient(online=False), Storage(paths.db_path), Settings().sanitize())
    monkeypatch.setattr(cli, "build_service", lambda data_dir=None: (service, paths))
    code = cli.main(["refresh"])
    captured = capsys.readouterr()
    assert code == 2
    assert "TSETMC" in captured.err
    assert service.client.calls == 0  # no request attempted after the failed ping


def test_signal_command_prints_reasons_from_stored_data(tmp_path, capsys):
    paths = seed_demo_db(tmp_path)
    code = cli.main(["--data-dir", str(paths.data_dir), "signal", "--symbol", "عیار"])
    out = capsys.readouterr().out
    assert code == 0
    assert "سیگنال" in out
    assert "دلایل" in out
    assert "حباب NAV" in out
    assert "اطمینان" in out


def test_backtest_command_offline(tmp_path, capsys):
    paths = seed_demo_db(tmp_path)
    code = cli.main(["backtest", "--symbol", "عیار", "--days", "200", "--offline", "--data-dir", str(paths.data_dir)])
    out = capsys.readouterr().out
    assert code == 0
    assert "بک‌تست عیار" in out
    assert "تعداد معامله" in out
    assert "هزینه هر طرف" in out
    assert "۰٫۱۵٪" in out  # fee_bps=15 -> 0.15 percent
    assert "نگه داشتن صندوق" in out


def test_backtest_command_without_data_reports_error(tmp_path, monkeypatch, capsys):
    paths = AppPaths.create(tmp_path / "empty")
    service = MarketService(DemoClient(online=False), Storage(paths.db_path), Settings().sanitize())
    monkeypatch.setattr(cli, "build_service", lambda data_dir=None: (service, paths))
    code = cli.main(["backtest", "--symbol", "طلا", "--days", "200", "--offline"])
    captured = capsys.readouterr()
    assert code == 2
    assert "پیدا نشد" in captured.err
    assert service.client.calls == 0  # offline: no search attempt


def test_signal_command_fails_fast_when_offline_and_unknown(tmp_path, monkeypatch, capsys):
    paths = AppPaths.create(tmp_path / "empty2")
    service = MarketService(DemoClient(online=False), Storage(paths.db_path), Settings().sanitize())
    monkeypatch.setattr(cli, "build_service", lambda data_dir=None: (service, paths))
    code = cli.main(["signal", "--symbol", "طلا"])
    captured = capsys.readouterr()
    assert code == 2
    assert "پیدا نشد" in captured.err
    assert service.client.calls == 0


def test_data_migration_error_prints_persian_message(monkeypatch, capsys):
    def boom(data_dir=None):
        raise DataMigrationError("انتقال داده‌های قدیمی ویرو ممکن نشد")

    monkeypatch.setattr(cli, "build_service", boom)
    assert cli.main(["status"]) == 1
    err = capsys.readouterr().err
    assert "انتقال داده‌های قدیمی" in err


def test_global_data_dir_can_come_before_or_after_subcommand(tmp_path, capsys):
    paths = seed_demo_db(tmp_path)
    assert cli.main(["--data-dir", str(paths.data_dir), "status"]) == 0
    first = capsys.readouterr().out
    assert cli.main(["status", "--data-dir", str(paths.data_dir)]) == 0
    second = capsys.readouterr().out
    assert "صندوق‌های شناسایی‌شده: ۲۷" in first
    assert "کندل‌های ذخیره‌شده: ۲۰۰" in second
    assert len(GOLD_FUNDS) == 27
