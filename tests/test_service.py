"""Integration tests for MarketService with a fake TSETMC client (no network)."""

from __future__ import annotations

from datetime import datetime

import pytest

from conftest import candles_from_closes, wave_closes
from viro.config import Settings
from viro.data.funds import GOLD_FUNDS
from viro.data.service import MarketService
from viro.data.storage import Storage
from viro.data.tsetmc import NetworkError
from viro.market_hours import TEHRAN_TZ
from viro.textfmt import normalize_fa

WAVE = candles_from_closes(wave_closes(200))
AIYAR_INS = "34144395039913456"


class FakeClient:
    def __init__(self, candles=None, nav=9_500.0, fail_ins=()):
        self.candles = candles if candles is not None else {}
        self.nav = nav
        self.fail_ins = set(fail_ins)
        self.search_map = {}
        self.search_calls = []
        self.daily_calls = []

    def search(self, query):
        self.search_calls.append(query)
        if query in self.search_map:
            return self.search_map[query]
        symbol = normalize_fa(query)
        ins = self._ins_for(symbol)
        return [
            {"ins_code": ins, "symbol": symbol, "raw_symbol": query, "name": f"صندوق {query}", "flow": 4, "flow_title": "بورس کالا"},
            {"ins_code": "999999999", "symbol": symbol + "۲", "raw_symbol": query + "۲", "name": "سایر", "flow": 4, "flow_title": ""},
        ]

    def _ins_for(self, symbol):
        for sym, _latin, _name, hint in GOLD_FUNDS:
            if normalize_fa(sym) == symbol:
                return hint or str(abs(hash(sym)) % 10**15 + 10**14)
        return "123456789"

    def daily_candles(self, ins_code, n=0):
        self.daily_calls.append((ins_code, n))
        if ins_code in self.fail_ins:
            raise NetworkError("شبکه در دسترس نیست")
        bars = self.candles.get(ins_code, [])
        if n and n > 0:
            return bars[-n:]
        return bars

    def instrument_info(self, ins_code):
        if ins_code in self.fail_ins:
            raise NetworkError("شبکه در دسترس نیست")
        return {"ins_code": ins_code, "nav": self.nav}

    def etf_nav_fallback(self, ins_code):
        return None


@pytest.fixture
def service(tmp_path):
    store = Storage(tmp_path / "v.db")
    client = FakeClient(candles={AIYAR_INS: WAVE})
    svc = MarketService(client, store, Settings().sanitize())
    svc.seed_catalog()
    return svc


def test_catalog_seed_is_gold_only_and_idempotent(service):
    funds = service.seed_catalog()
    assert len(funds) == len(GOLD_FUNDS)
    assert 25 <= len(funds) <= 40
    symbols = {f.symbol for f in funds}
    assert {"عیار", "طلا", "کهربا", "گنج", "زر", "ناب", "مثقال"} <= symbols
    # no stocks or silver
    for forbidden in ("فولاد", "خودرو", "نقره", "سیمان", "شستا"):
        assert forbidden not in symbols
    assert all(f.resolved is False for f in funds)
    assert len(service.seed_catalog()) == len(GOLD_FUNDS)


def test_resolve_pending_sets_ins_codes(service):
    errors = service.resolve_pending()
    assert errors == []
    funds = service.storage.list_funds()
    assert all(f.resolved for f in funds)
    aiyar = service.storage.get_fund("عیار")
    assert aiyar.ins_code == AIYAR_INS
    # every insCode is numeric digits
    assert all(f.ins_code.isdigit() for f in funds)


def test_resolution_falls_back_to_catalog_hint(service):
    # Search returns nothing for "طلا" -> catalog hint must be used.
    service.client.search_map["طلا"] = []
    service.resolve_pending()
    tala = service.storage.get_fund("طلا")
    assert tala.resolved is True
    assert tala.ins_code == "46700660505281784"


def test_refresh_fund_stores_candles_nav_and_signal(service):
    service.resolve_pending()
    fund = service.storage.get_fund("عیار")
    now = datetime(2026, 12, 20, 10, 30, tzinfo=TEHRAN_TZ)  # Sunday, market open
    result, err = service.refresh_fund(fund, now=now)
    assert err is None
    assert result is not None
    assert result.symbol == "عیار"
    assert result.market_open is True
    # Incremental refresh asks for 30 bars; a full sync stores the whole history.
    assert service.storage.candle_count(AIYAR_INS) == 30
    assert service.client.daily_calls[-1] == (AIYAR_INS, 30)
    service.sync_fund(fund, full=True)
    assert service.storage.candle_count(AIYAR_INS) == 200
    assert service.client.daily_calls[-1] == (AIYAR_INS, 0)
    assert service.storage.latest_nav(AIYAR_INS) == pytest.approx(9_500.0)
    saved = service.storage.get_last_signal(AIYAR_INS)
    assert saved["action"] == result.action
    assert len(saved["reasons"]) == 11


def test_closed_market_sets_flag_and_note(service):
    service.resolve_pending()
    fund = service.storage.get_fund("عیار")
    service.sync_fund(fund)
    now = datetime(2026, 12, 25, 11, 0, tzinfo=TEHRAN_TZ)  # Friday
    result = service.compute_signal(fund, now=now)
    assert result.market_open is False
    assert result.action_fa in {"خرید", "فروش", "نگه دار"}
    assert "معاملاتی نیست" in result.market_note_fa or "بسته" in result.market_note_fa


def test_quotes_table(service):
    service.resolve_pending()
    fund = service.storage.get_fund("عیار")
    service.refresh_fund(fund, now=datetime(2026, 12, 20, 10, 0, tzinfo=TEHRAN_TZ))
    quotes = service.quotes()
    assert len(quotes) == len(GOLD_FUNDS)
    aiyar = next(q for q in quotes if q.symbol == "عیار")
    last, prev = WAVE[-1], WAVE[-2]
    assert aiyar.price == pytest.approx(last.close)
    assert aiyar.change_pct == pytest.approx((last.close - prev.close) / prev.close * 100, rel=1e-6)
    assert aiyar.nav == pytest.approx(9_500.0)
    assert aiyar.bubble_pct == pytest.approx((last.close - 9_500.0) / 9_500.0 * 100, rel=1e-6)
    assert aiyar.action in {"BUY", "SELL", "HOLD"}
    # Funds without data show a Persian error instead of crashing.
    other = next(q for q in quotes if q.symbol == "طلا")
    assert other.error is not None
    assert other.price == 0.0


def test_refresh_all_collects_errors(service):
    service.client.fail_ins = {AIYAR_INS}
    service.resolve_pending()  # would fail too because search doesn't touch fail_ins
    summary = service.refresh_all(now=datetime(2026, 12, 20, 10, 0, tzinfo=TEHRAN_TZ))
    assert AIYAR_INS in service.client.fail_ins
    assert summary["total"] == len(GOLD_FUNDS)
    assert summary["ok"] == summary["total"] - 1
    assert "عیار" in summary["errors"]


def test_compute_signal_without_data(service):
    service.resolve_pending()
    fund = service.storage.get_fund("طلا")
    result = service.compute_signal(fund)
    assert result.action == "HOLD"
    assert result.confidence == 0.0
    assert result.symbol == "طلا"


def test_backtest_fund_offline(service):
    service.resolve_pending()
    fund = service.storage.get_fund("عیار")
    service.sync_fund(fund, full=True)
    result, table = service.backtest_fund(fund, days=200, tune=False, ensure_data=False)
    assert result.symbol == "عیار"
    assert result.num_trades >= 1
    assert table is None
    best, grid = service.backtest_fund(fund, days=200, tune=True, ensure_data=False, progress=None)
    assert len(grid) == 25
    assert "برازش درون‌نمونه" in best.verdict_fa


def test_backtest_fund_insufficient_data(service):
    service.resolve_pending()
    empty = service.storage.get_fund("طلا")
    service.client.candles.clear()
    with pytest.raises(ValueError, match="داده کافی"):
        service.backtest_fund(empty, days=200, ensure_data=True)
