"""Tests for the 18-karat gold data source (TGJU), signal, estimate and storage."""

from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import patch

import pytest
import requests

from conftest import candles_from_closes, wave_closes
from viro.backtest import BacktestResult
from viro.config import AppPaths, Settings
from viro.data.gold18 import (
    GOLD18_KEY,
    GOLD18_SOURCE,
    GOLD18_SYMBOL,
    TGJU_HOST,
    TGJU_URL,
    Gold18Client,
    Gold18DataError,
    Gold18Error,
    Gold18NetworkError,
    parse_date,
    parse_price,
    parse_summary_payload,
)
from viro.data.service import MarketService
from viro.data.storage import Storage
from viro.market_hours import TEHRAN_TZ
from viro.signals import SignalEngine


class DummyTsetmc:
    def ping(self):
        return False


class FakeGoldClient:
    def __init__(self, bars=None, fail=None):
        self.bars = list(bars) if bars is not None else candles_from_closes(wave_closes(150, base=20_000_000.0))
        self.fail = fail
        self.calls = 0

    def fetch_daily(self):
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return list(self.bars)


class FakeResponse:
    def __init__(self, status=200, chunks=None, body=b""):
        self.status_code = status
        self._chunks = chunks if chunks is not None else [body]
        self.closed = False

    def iter_content(self, size):
        for chunk in self._chunks:
            if chunk:
                yield chunk

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


def sample_payload():
    # Same layout as api.tgju.org: newest first, [open, low, high, close, change, pct, date, jalali]
    return {
        "recordsTotal": 4,
        "data": [
            ["250,367,000", "248,859,000", "250,369,000", "249,314,000",
             '<span class="low" dir="ltr">1055000</span>',
             '<span class="low" dir="ltr">0.42%</span>', "2026/12/24", "1405/10/03"],
            ["249,389,000", "249,388,000", "250,946,000", "250,369,000",
             '<span class="low" dir="ltr">1478000</span>',
             '<span class="low" dir="ltr">0.59%</span>', "2026/12/22", "1405/10/01"],
            ["247,550,000", "247,461,000", "252,793,000", "251,847,000",
             '<span class="high" dir="ltr">3463000</span>',
             '<span class="high" dir="ltr">1.39%</span>', "2026/12/21", "1405/09/30"],
            ["252,031,000", "248,299,000", "252,098,000", "248,384,000",
             '<span class="low" dir="ltr">3643000</span>',
             '<span class="low" dir="ltr">1.47%</span>', "2026/12/20", "1405/09/29"],
        ],
    }


def make_service(tmp_path, gold_client=None, settings=None):
    paths = AppPaths.create(tmp_path / "data")
    settings = settings or Settings().sanitize()
    service = MarketService(
        DummyTsetmc(),
        Storage(paths.db_path),
        settings,
        gold_client=gold_client or FakeGoldClient(),
    )
    return service, paths, settings


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def test_parse_price_handles_commas_and_html_spans():
    assert parse_price("250,367,000") == 250_367_000.0
    assert parse_price('<span class="low" dir="ltr">1055000</span>') == 1_055_000.0
    assert parse_price("۰٫۴۲") == pytest.approx(0.42)
    assert parse_price("250٬000") == 250_000.0
    assert parse_price("-") is None
    assert parse_price("") is None
    assert parse_price(None) is None
    assert parse_price("nan") is None
    assert parse_price(float("inf")) is None


def test_parse_date_converts_tgju_dates_to_iso():
    assert parse_date("2026/12/24") == "2026-12-24"
    assert parse_date("2026-01-02") == "2026-01-02"
    assert parse_date("24/12/2026") is None
    assert parse_date("") is None
    assert parse_date(None) is None
    assert parse_date("1999/12/31") is None


def test_parse_summary_payload_sorts_and_builds_candles():
    candles = parse_summary_payload(sample_payload())
    assert [c.date for c in candles] == ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-24"]
    last = candles[-1]
    assert last.open == 250_367_000.0
    assert last.low == 248_859_000.0
    assert last.high == 250_369_000.0
    assert last.close == 249_314_000.0
    assert last.last == last.close
    assert last.volume == 0.0
    for c in candles:
        assert c.low <= c.open <= c.high
        assert c.low <= c.close <= c.high


def test_parse_summary_payload_skips_bad_rows_and_deduplicates():
    payload = sample_payload()
    payload["data"].extend(
        [
            ["-", "-", "-", "-", "-", "-", "2026/12/23", "1405/10/02"],
            ["1", "1", "1", "1", "0", "0", "bad-date", "x"],
            ["1", "1", "1", "1", "0", "0", "2026/12/24", "dup-old"],
            "not-a-row",
        ]
    )
    candles = parse_summary_payload(payload)
    dates = [c.date for c in candles]
    assert dates == ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-24"]
    assert candles[-1].close == 1.0  # the later duplicate row wins


def test_parse_summary_payload_rejects_bad_shapes():
    with pytest.raises(Gold18DataError):
        parse_summary_payload({})
    with pytest.raises(Gold18DataError):
        parse_summary_payload({"data": "nope"})
    with pytest.raises(Gold18DataError):
        parse_summary_payload({"data": []})
    with pytest.raises(Gold18DataError):
        parse_summary_payload([{"close": 1}])


# --------------------------------------------------------------------------- #
# TGJU client
# --------------------------------------------------------------------------- #
def test_client_fetches_and_parses_tgju_json():
    body = json.dumps(sample_payload()).encode("utf-8")
    session = FakeSession([FakeResponse(200, body=body)])
    client = Gold18Client(session=session, retries=0)
    candles = client.fetch_daily()
    assert len(candles) == 4
    assert candles[-1].close == 249_314_000.0
    url, kwargs = session.calls[0]
    assert url == TGJU_URL
    assert url.startswith("https://api.tgju.org/")
    assert kwargs["allow_redirects"] is False
    assert kwargs["timeout"] == 12.0
    assert kwargs["stream"] is True
    assert "User-Agent" in kwargs["headers"]


def test_client_rejects_other_hosts():
    with pytest.raises(ValueError):
        Gold18Client(url="http://api.tgju.org/x")
    with pytest.raises(ValueError):
        Gold18Client(url="https://evil.example.com/geram18")


def test_client_retries_network_error_then_succeeds():
    body = json.dumps(sample_payload()).encode("utf-8")
    good = FakeResponse(200, body=body)
    session = FakeSession([requests.ConnectionError("boom"), good])
    client = Gold18Client(session=session, retries=1, backoff=0.0)
    candles = client.fetch_daily()
    assert len(candles) == 4
    assert len(session.calls) == 2


def test_client_network_error_after_retries():
    session = FakeSession([requests.Timeout("slow")])
    client = Gold18Client(session=session, retries=1, backoff=0.0)
    with pytest.raises(Gold18NetworkError):
        client.fetch_daily()
    assert len(session.calls) == 2


def test_client_non_200_raises_network_error():
    session = FakeSession([FakeResponse(503, body=b"down")])
    client = Gold18Client(session=session, retries=0)
    with pytest.raises(Gold18NetworkError) as exc:
        client.fetch_daily()
    assert "503" in str(exc.value)


def test_client_bad_json_raises_data_error():
    session = FakeSession([FakeResponse(200, body=b"<html>not json</html>")])
    client = Gold18Client(session=session, retries=0)
    with pytest.raises(Gold18DataError):
        client.fetch_daily()


def test_client_rejects_oversized_response(monkeypatch):
    from viro.data import gold18 as module

    monkeypatch.setattr(module, "MAX_RESPONSE_BYTES", 100)
    session = FakeSession([FakeResponse(200, chunks=[b"x" * 60, b"y" * 60])])
    client = Gold18Client(session=session, retries=0)
    with pytest.raises(Gold18DataError):
        client.fetch_daily()


def test_client_does_not_retry_data_errors():
    session = FakeSession([FakeResponse(200, body=b"bad")])
    client = Gold18Client(session=session, retries=2, backoff=0.0)
    with pytest.raises(Gold18DataError):
        client.fetch_daily()
    assert len(session.calls) == 1


# --------------------------------------------------------------------------- #
# Service: storage, quote, signal, estimate
# --------------------------------------------------------------------------- #
def test_sync_gold18_stores_history_meta_quote_and_signal(tmp_path):
    gold = FakeGoldClient()
    service, _paths, _settings = make_service(tmp_path, gold)
    now = datetime(2026, 12, 25, 10, 0, tzinfo=TEHRAN_TZ)
    summary = service.sync_gold18(force=True, now=now)
    assert summary["ok"] is True and summary["skipped"] is False
    assert summary["candles"] == 150
    assert summary["last_date"] == gold.bars[-1].date
    assert summary["price"] == gold.bars[-1].close
    assert service.storage.candle_count(GOLD18_KEY) == 150
    assert service.storage.get_meta("gold18_fetched_at") == now.isoformat(timespec="seconds")
    assert service.storage.get_meta("gold18_last_date") == gold.bars[-1].date

    quote = service.gold18_quote()
    last, prev = gold.bars[-1], gold.bars[-2]
    assert quote.price == last.close
    assert quote.open == last.open and quote.high == last.high and quote.low == last.low
    assert quote.change_abs == pytest.approx(last.close - prev.close)
    assert quote.change_pct == pytest.approx((last.close - prev.close) / prev.close * 100.0)
    assert quote.date == last.date
    assert quote.fetched_at == now.isoformat(timespec="seconds")
    assert quote.source == GOLD18_SOURCE == "TGJU"
    assert quote.error is None

    signal = service.compute_gold18_signal(now=now)
    assert signal.symbol == GOLD18_SYMBOL
    assert signal.ins_code == GOLD18_KEY
    assert len(signal.reasons) == 11
    assert signal.price == last.close
    stored = service.storage.get_last_signal(GOLD18_KEY)
    assert stored is not None and stored["action"] == signal.action
    # Fund table storage is not affected by the reserved gold key.
    assert service.storage.list_funds() == []


def test_sync_gold18_throttles_unless_forced(tmp_path):
    gold = FakeGoldClient()
    service, _paths, _settings = make_service(tmp_path, gold)
    t0 = datetime(2026, 12, 25, 10, 0, tzinfo=TEHRAN_TZ)
    assert service.sync_gold18(force=True, now=t0)["skipped"] is False
    assert gold.calls == 1
    skipped = service.sync_gold18(force=False, now=t0, min_interval_sec=300)
    assert skipped["ok"] is True and skipped["skipped"] is True
    assert gold.calls == 1
    assert service.sync_gold18(force=False, now=t0, min_interval_sec=0)["skipped"] is False
    assert gold.calls == 2
    assert service.sync_gold18(force=True, now=t0)["skipped"] is False
    assert gold.calls == 3


def test_sync_gold18_error_keeps_previous_data_and_reports_error(tmp_path):
    before = candles_from_closes(wave_closes(90, base=20_000_000.0))
    gold = FakeGoldClient(bars=before)
    service, _paths, _settings = make_service(tmp_path, gold)
    assert service.sync_gold18(force=True)["ok"] is True
    fetched_before = service.storage.get_meta("gold18_fetched_at")

    gold.fail = Gold18Error("TGJU قطع است")
    failed = service.sync_gold18(force=True)
    assert failed["ok"] is False
    assert "TGJU قطع است" in failed["error"]
    assert failed["price"] == before[-1].close
    quote = service.gold18_quote()
    assert quote.price == before[-1].close  # old price is kept
    assert "TGJU قطع است" in (quote.error or "")
    assert service.storage.get_meta("gold18_fetched_at") == fetched_before


def test_gold18_quote_without_data_reports_error(tmp_path):
    service, _paths, _settings = make_service(tmp_path, FakeGoldClient(fail=Gold18NetworkError("دسترسی نیست")))
    result = service.sync_gold18(force=True)
    assert result["ok"] is False
    quote = service.gold18_quote()
    assert quote.price == 0.0
    assert quote.date == ""
    assert "دسترسی نیست" in (quote.error or "")
    assert service.compute_gold18_signal(save=True).price == 0.0


def test_gold18_signal_uses_the_same_engine_logic(tmp_path):
    settings = Settings().sanitize()
    settings.buy_threshold = 0.15
    settings.sell_threshold = -0.25
    bars = candles_from_closes(wave_closes(160, base=20_000_000.0))
    gold = FakeGoldClient(bars=bars)
    service, _paths, _settings = make_service(tmp_path, gold, settings)
    service.sync_gold18(force=True)
    result = service.compute_gold18_signal(save=False)
    expected = SignalEngine(
        weights=settings.normalized_weights(),
        buy_threshold=settings.buy_threshold,
        sell_threshold=settings.sell_threshold,
    ).analyze(bars[-260:], symbol=GOLD18_SYMBOL, ins_code=GOLD18_KEY, nav=None, market_open=True)
    assert result.action == expected.action
    assert result.score == pytest.approx(expected.score)
    assert result.confidence == pytest.approx(expected.confidence)
    assert result.stop_loss == pytest.approx(expected.stop_loss)
    assert result.take_profit == pytest.approx(expected.take_profit)
    # Gold has no volume and no NAV: those two indicators stay neutral.
    by_key = {v.indicator: v for v in result.votes}
    assert by_key["volume"].score == 0.0
    assert by_key["nav"].score == 0.0
    assert result.stop_loss == pytest.approx(result.price - 2.0 * result.atr)
    assert result.take_profit == pytest.approx(result.price + 3.0 * result.atr)


def test_gold18_estimate_returns_real_backtest_results(tmp_path):
    settings = Settings().sanitize()
    bars = candles_from_closes(wave_closes(200, base=20_000_000.0))
    service, _paths, _settings = make_service(tmp_path, FakeGoldClient(bars=bars), settings)
    service.sync_gold18(force=True)

    result_90, err_90 = service.gold18_estimate(90)
    assert err_90 == ""
    assert isinstance(result_90, BacktestResult)
    assert result_90.symbol == GOLD18_SYMBOL
    assert result_90.ins_code == GOLD18_KEY
    assert result_90.bars == 90
    window_90 = bars[-90:]
    assert result_90.start_date == window_90[60].date  # after the 60-bar warm-up
    assert result_90.end_date == bars[-1].date
    assert result_90.fee_bps == settings.fee_bps
    assert result_90.slippage_bps == settings.slippage_bps
    assert result_90.buy_threshold == settings.buy_threshold
    assert result_90.verdict_fa

    result_365, err_365 = service.gold18_estimate(365)
    assert err_365 == ""
    assert result_365.bars == 200  # only the stored history is available
    assert result_365.start_date == bars[60].date
    assert result_365.end_date == bars[-1].date


def test_gold18_estimate_reports_insufficient_data(tmp_path):
    short = candles_from_closes(wave_closes(30, base=20_000_000.0))
    service, _paths, _settings = make_service(tmp_path, FakeGoldClient(bars=short))
    service.sync_gold18(force=True)
    result, err = service.gold18_estimate(90)
    assert result is None
    assert "داده کافی" in err
    assert "۳۰" in err

    empty_service, _p, _s = make_service(tmp_path / "empty")
    result, err = empty_service.gold18_estimate(90)
    assert result is None
    assert "ذخیره نشده" in err


def test_gold18_uses_separate_storage_from_fund_candles(tmp_path):
    service, _paths, _settings = make_service(tmp_path, FakeGoldClient())
    service.storage.upsert_candles("123456", candles_from_closes(wave_closes(10)))
    service.sync_gold18(force=True)
    assert service.storage.candle_count(GOLD18_KEY) == 150
    assert service.storage.candle_count("123456") == 10
    assert service.gold18_quote().price > 0
    assert service.storage.latest_candles("123456", 1)[0].close < 100_000  # untouched fund data
