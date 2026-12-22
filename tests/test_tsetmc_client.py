"""Tests for the TSETMC client using a fake HTTP session (no network)."""

from __future__ import annotations

import json

import pytest
import requests

from viro.data.tsetmc import (
    BASE_HOST,
    DataError,
    NetworkError,
    TsetmcClient,
    deven_to_int,
    parse_deven,
    parse_heven,
    to_float,
    validate_ins_code,
)


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.closed = False

    def iter_content(self, chunk_size=65536):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.responses.pop(0) if self.responses else FakeResponse(200, b"{}")
        if isinstance(item, Exception):
            raise item
        return item


def json_response(payload, status=200, headers=None) -> FakeResponse:
    return FakeResponse(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers)


def make_client(responses, retries=0):
    session = FakeSession(responses)
    client = TsetmcClient(timeout=5, retries=retries, backoff=0, session=session)
    return client, session


# --------------------------------------------------------------------------- #
# URL safety
# --------------------------------------------------------------------------- #
class TestUrlSafety:
    def test_url_is_https_tsetmc_only(self):
        client, _ = make_client([])
        url = client.build_url("Instrument/GetInstrumentSearch/%D8%B9%DB%8C%D8%A7%D8%B1")
        assert url.startswith(f"https://{BASE_HOST}/api/")
        assert "Instrument/GetInstrumentSearch" in url

    @pytest.mark.parametrize(
        "path",
        ["http://evil.com/x", "//evil.com/x", "../Fund/GetFunds/5", "Instrument/../../evil", "bad path", ""],
    )
    def test_bad_paths_rejected(self, path):
        client, _ = make_client([])
        with pytest.raises(ValueError):
            client.build_url(path)

    def test_invalid_ins_code_rejected(self):
        for bad in ["", "abc", "../123", "12 34", None]:
            with pytest.raises(ValueError):
                validate_ins_code(bad)
        assert validate_ins_code("34144395039913456") == "34144395039913456"

    def test_request_disables_redirects_and_sets_timeout(self):
        client, session = make_client([json_response({"instrumentSearch": []})])
        client.search("عیار")
        url, kwargs = session.calls[0]
        assert kwargs["allow_redirects"] is False
        assert kwargs["timeout"][1] == 5.0
        assert kwargs["stream"] is True
        assert url.startswith("https://cdn.tsetmc.com/api/Instrument/GetInstrumentSearch/")

    def test_search_query_is_percent_encoded(self):
        client, session = make_client([json_response({"instrumentSearch": []})])
        client.search("رز ترنج")
        url = session.calls[0][0]
        assert " " not in url and "رز" not in url


# --------------------------------------------------------------------------- #
# Error handling
# --------------------------------------------------------------------------- #
class TestErrors:
    def test_invalid_json_raises_data_error(self):
        client, _ = make_client([FakeResponse(200, b"<html>not json</html>"), FakeResponse(200, b"<html>not json</html>")], retries=1)
        with pytest.raises(DataError):
            client.search("عیار")

    def test_empty_body_raises_data_error(self):
        client, _ = make_client([FakeResponse(200, b"")])
        with pytest.raises(DataError):
            client.search("عیار")

    def test_non_200_raises_network_error(self):
        client, _ = make_client([FakeResponse(503, b"busy")])
        with pytest.raises(NetworkError):
            client.search("عیار")

    def test_timeout_raises_network_error_after_retries(self):
        session = FakeSession([requests.Timeout("slow"), requests.Timeout("slow"), requests.Timeout("slow")])
        client = TsetmcClient(timeout=1, retries=2, backoff=0, session=session)
        with pytest.raises(NetworkError, match="اتصال"):
            client.search("عیار")
        assert len(session.calls) == 3

    def test_connection_error_then_success_retries(self):
        session = FakeSession(
            [requests.ConnectionError("down"), json_response({"instrumentSearch": [{"insCode": "123456", "lVal18AFC": "عیار", "lVal30": "صندوق طلای عیار مفید", "flow": 4}]})]
        )
        client = TsetmcClient(timeout=1, retries=1, backoff=0, session=session)
        results = client.search("عیار")
        assert len(results) == 1
        assert len(session.calls) == 2

    def test_oversized_response_is_rejected(self):
        huge = FakeResponse(200, b"{}", headers={"Content-Length": str(100 * 1024 * 1024)})
        client, _ = make_client([huge])
        with pytest.raises(DataError):
            client.search("عیار")

    def test_response_closed_after_read(self):
        resp = json_response({"instrumentSearch": []})
        client, _ = make_client([resp])
        client.search("عیار")
        assert resp.closed is True

    def test_redirect_status_is_not_followed(self):
        resp = FakeResponse(302, b"", headers={"Location": "https://evil.example/"})
        client, session = make_client([resp])
        with pytest.raises(NetworkError):
            client.search("عیار")
        assert session.calls[0][1]["allow_redirects"] is False

    def test_empty_search_query_rejected(self):
        client, _ = make_client([])
        with pytest.raises(ValueError):
            client.search("   ")


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
class TestParsing:
    def test_helpers(self):
        assert to_float("12.5") == 12.5
        assert to_float(None) == 0.0
        assert to_float("nan") == 0.0
        assert to_float(-5) == 0.0
        assert parse_deven(20261220) == "2026-12-20"
        assert parse_deven("20261220") == "2026-12-20"
        assert parse_deven(20261340) is None
        assert parse_deven("abc") is None
        assert parse_deven(0) is None
        assert parse_heven(93000) == "09:30"
        assert parse_heven(123045) == "12:30"
        assert parse_heven(None) == ""
        assert parse_heven(999999) == ""
        assert deven_to_int("2026-12-20") == 20261220

    def test_search_parses_and_normalizes(self):
        payload = {
            "instrumentSearch": [
                {"insCode": "34144395039913456", "lVal30": "صندوق طلاي عيار مفيد", "lVal18AFC": "عيار", "flow": 4, "flowTitle": "بورس کالا"},
                {"insCode": "bad", "lVal30": "نامعتبر", "lVal18AFC": "x"},
                "not-a-dict",
            ]
        }
        client, _ = make_client([json_response(payload)])
        results = client.search("عیار")
        assert len(results) == 1
        assert results[0]["ins_code"] == "34144395039913456"
        assert results[0]["symbol"] == "عیار"  # Arabic yeh normalized to Persian yeh
        assert results[0]["name"] == "صندوق طلای عیار مفید"
        assert results[0]["raw_symbol"] == "عيار"
        assert results[0]["flow"] == 4

    def test_daily_candles_parsing_sorting_and_fallback(self):
        payload = {
            "closingPriceDaily": [
                # Newest first, as TSETMC returns it.
                {"dEven": 20261220, "pClosing": 672000.0, "pDrCotVal": 671000.0, "priceFirst": 668000.0, "priceMax": 675000.0, "priceMin": 665000.0, "priceYesterday": 670000.0, "qTotTran5J": 1200000.0, "qTotCap": 806400000000.0, "zTotTran": 5200.0},
                {"dEven": 20261219, "pClosing": 0.0, "pDrCotVal": 670500.0, "priceFirst": 0.0, "priceMax": 0.0, "priceMin": 0.0, "priceYesterday": 669000.0, "qTotTran5J": 900000.0, "qTotCap": 600000000000.0, "zTotTran": 4000.0},
                {"dEven": "bad", "pClosing": 100.0},
                {"dEven": 20261218, "pClosing": 0.0, "pDrCotVal": 0.0, "priceYesterday": 0.0},  # no price at all -> skipped
                {"dEven": 20261220, "pClosing": 672500.0, "pDrCotVal": 672000.0, "priceFirst": 668000.0, "priceMax": 675000.0, "priceMin": 665000.0, "priceYesterday": 670000.0, "qTotTran5J": 1300000.0, "qTotCap": 806400000000.0, "zTotTran": 5300.0},
            ]
        }
        client, session = make_client([json_response(payload)])
        candles = client.daily_candles("34144395039913456", 30)
        assert [c.date for c in candles] == ["2026-12-19", "2026-12-20"]
        assert candles[-1].close == 672500.0  # duplicate date: last row wins
        assert candles[-1].volume == 1300000.0
        old = candles[0]
        assert old.close == 670500.0  # fallback to last price when pClosing is 0
        assert old.open == 670500.0  # open fallback
        assert old.high == 670500.0 and old.low == 670500.0
        assert session.calls[0][0].endswith("/ClosingPrice/GetClosingPriceDailyList/34144395039913456/30")

    def test_daily_candles_empty_payload(self):
        client, _ = make_client([json_response({}), json_response({"closingPriceDaily": None})])
        assert client.daily_candles("34144395039913456", 0) == []
        assert client.daily_candles("34144395039913456", 0) == []

    def test_instrument_info_nav(self):
        payload = {"instrumentInfo": {"lVal18AFC": "عیار", "lVal30": "صندوق طلای عیار مفید", "nav": 610000.0, "etfIssuedUnit": 123.0}}
        client, _ = make_client([json_response(payload)])
        info = client.instrument_info("34144395039913456")
        assert info["nav"] == 610000.0
        assert info["etf_issued_unit"] == 123.0

    def test_instrument_info_zero_nav_becomes_none(self):
        client, _ = make_client([json_response({"instrumentInfo": {"nav": 0.0, "lVal18AFC": "x"}}), json_response({"instrumentInfo": None})])
        assert client.instrument_info("111111")["nav"] is None
        assert client.instrument_info("111111") == {}

    def test_etf_nav_fallback(self):
        payload = {"etf": {"insCode": "111111", "deven": 20260713, "hEven": 172700, "pRedTran": 0.0, "pSubTran": 101000.0, "iClose": 100000.0}}
        client, _ = make_client([json_response(payload)])
        out = client.etf_nav_fallback("111111")
        assert out["nav"] == 101000.0
        assert out["source"] == "etf:pSubTran"
        assert out["deven"] == "2026-07-13"
        assert out["time"] == "17:27"

    def test_etf_nav_fallback_missing(self):
        client, _ = make_client([json_response({"etf": None})])
        assert client.etf_nav_fallback("111111") is None

    def test_quote(self):
        payload = {"closingPriceInfo": {"pDrCotVal": 671000.0, "pClosing": 672000.0, "priceYesterday": 670000.0, "priceFirst": 668000.0, "priceMax": 675000.0, "priceMin": 665000.0, "qTotTran5J": 1200.0, "qTotCap": 800.0, "zTotTran": 52.0, "dEven": 20261220, "hEven": 123000}}
        client, _ = make_client([json_response(payload)])
        q = client.quote("34144395039913456")
        assert q["last"] == 671000.0 and q["close"] == 672000.0
        assert q["date"] == "2026-12-20" and q["time"] == "12:30"

    def test_intraday(self):
        payload = {"closingPriceHistory": [
            {"hEven": 90500, "pDrCotVal": 671000.0, "qTotTran5J": 100.0},
            {"hEven": 90000, "pDrCotVal": 670000.0, "qTotTran5J": 50.0},
            {"hEven": "bad", "pDrCotVal": 1.0},
        ]}
        client, session = make_client([json_response(payload)])
        bars = client.intraday("34144395039913456", "2026-12-20")
        assert [b["time"] for b in bars] == ["09:00", "09:05"]
        assert bars[-1]["price"] == 671000.0
        assert session.calls[0][0].endswith("/ClosingPrice/GetClosingPriceHistory/34144395039913456/20261220")

    def test_intraday_invalid_date(self):
        client, _ = make_client([])
        with pytest.raises(ValueError):
            client.intraday("34144395039913456", "not-a-date")
