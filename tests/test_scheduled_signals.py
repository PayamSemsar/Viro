"""Tests for the three-per-day signal schedule and its storage."""

from __future__ import annotations

from datetime import datetime, timezone

from conftest import candles_from_closes, zigzag_closes
from viro.config import AppPaths, Settings
from viro.data.gold18 import GOLD18_KEY, Gold18Error
from viro.data.service import MarketService
from viro.data.storage import Storage
from viro.market_hours import TEHRAN_TZ
from viro.scheduled_signals import SLOT_TIMES, current_slot, next_slot


def tehran(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=TEHRAN_TZ)


class FakeClient:
    def ping(self):
        return False


class FakeGoldClient:
    def __init__(self, bars=None, fail=None):
        self.bars = (
            bars if bars is not None else candles_from_closes(zigzag_closes(320, base=20_000_000.0))
        )
        self.fail = fail
        self.calls = 0

    def fetch_daily(self):
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return list(self.bars)


def make_service(tmp_path, gold_client=None):
    paths = AppPaths.create(tmp_path / "data")
    settings = Settings().sanitize()
    client = gold_client or FakeGoldClient()
    service = MarketService(FakeClient(), Storage(paths.db_path), settings, gold_client=client)
    return service, client


# --------------------------------------------------------------------- #
# Slot schedule (pure)
# --------------------------------------------------------------------- #
def test_slots_are_three_fixed_tehran_times():
    assert SLOT_TIMES == ("09:00", "14:00", "19:00")
    assert current_slot(tehran(2026, 12, 27, 8, 59)) is None  # before the first slot
    morning = current_slot(tehran(2026, 12, 27, 9, 0))
    assert (morning.day, morning.slot) == ("2026-12-27", "09:00")
    assert morning.due_at == tehran(2026, 12, 27, 9, 0)
    assert current_slot(tehran(2026, 12, 27, 13, 59)).slot == "09:00"
    assert current_slot(tehran(2026, 12, 27, 14, 0)).slot == "14:00"
    assert current_slot(tehran(2026, 12, 27, 18, 59)).slot == "14:00"
    assert current_slot(tehran(2026, 12, 27, 19, 0)).slot == "19:00"
    assert current_slot(tehran(2026, 12, 27, 23, 59)).slot == "19:00"
    assert current_slot(tehran(2026, 12, 28, 0, 0)) is None
    assert morning.window_end == tehran(2026, 12, 27, 14, 0)
    evening = current_slot(tehran(2026, 12, 27, 20, 0))
    assert evening.window_end == tehran(2026, 12, 28, 0, 0)


def test_utc_input_is_converted_to_tehran_time():
    # 05:30 UTC == 09:00 Tehran (UTC+03:30)
    slot = current_slot(datetime(2026, 12, 27, 5, 30, tzinfo=timezone.utc))
    assert slot is not None and slot.slot == "09:00" and slot.day == "2026-12-27"


def test_next_slot_today_and_tomorrow():
    early = next_slot(tehran(2026, 12, 27, 8, 0))
    assert (early.day, early.slot) == ("2026-12-27", "09:00")
    assert next_slot(tehran(2026, 12, 27, 9, 0)).slot == "14:00"
    assert next_slot(tehran(2026, 12, 27, 15, 0)).slot == "19:00"
    late = next_slot(tehran(2026, 12, 27, 19, 0))
    assert (late.day, late.slot) == ("2026-12-28", "09:00")


# --------------------------------------------------------------------- #
# Three signals per day, saved once per slot
# --------------------------------------------------------------------- #
def test_three_signals_per_day_are_created_once_each(tmp_path):
    service, client = make_service(tmp_path)
    day = (2026, 12, 27)

    # before 09:00 nothing is created and TGJU is not contacted
    before = service.run_scheduled_signal(now=tehran(*day, 8, 30))
    assert before["created"] is False and before["reason"] == "no_slot"
    assert client.calls == 0
    assert service.storage.count_scheduled_signals(GOLD18_KEY) == 0

    first = service.run_scheduled_signal(now=tehran(*day, 9, 0))
    assert first["created"] is True and first["reason"] == "created"
    assert first["fetched"] is True
    assert client.calls == 1
    # asking again in the same slot never creates a second signal or fetches again
    again = service.run_scheduled_signal(now=tehran(*day, 11, 45))
    assert again["created"] is False and again["reason"] == "exists"
    assert client.calls == 1

    second = service.run_scheduled_signal(now=tehran(*day, 14, 0))
    third = service.run_scheduled_signal(now=tehran(*day, 19, 0))
    assert second["created"] is True and third["created"] is True
    after = service.run_scheduled_signal(now=tehran(*day, 23, 59))
    assert after["created"] is False and after["reason"] == "exists"
    assert client.calls == 3

    records = service.scheduled_signals()
    assert [(r["day"], r["slot"]) for r in records] == [
        ("2026-12-27", "19:00"),
        ("2026-12-27", "14:00"),
        ("2026-12-27", "09:00"),
    ]
    assert service.storage.count_scheduled_signals(GOLD18_KEY) == 3
    assert service.has_pending_slot(now=tehran(*day, 20, 0)) is False
    assert service.has_pending_slot(now=tehran(2026, 12, 28, 9, 0)) is True

    # next day starts a new set of three slots
    next_day = service.run_scheduled_signal(now=tehran(2026, 12, 28, 9, 0))
    assert next_day["created"] is True
    assert service.storage.count_scheduled_signals(GOLD18_KEY) == 4


def test_catch_up_while_the_window_is_open(tmp_path):
    service, client = make_service(tmp_path)
    # App opens at 11:30: the 09:00 slot is still open -> it is filled now, marked delayed.
    result = service.run_scheduled_signal(now=tehran(2026, 12, 27, 11, 30))
    assert result["created"] is True
    rec = result["record"]
    assert (rec["day"], rec["slot"]) == ("2026-12-27", "09:00")
    assert rec["catch_up"] is True
    assert rec["computed_at"].startswith("2026-12-27T11:30")
    assert client.calls == 1

    # Created right at the slot time: not delayed.
    service2, _client2 = make_service(tmp_path / "ontime")
    ontime = service2.run_scheduled_signal(now=tehran(2026, 12, 27, 14, 2))
    assert ontime["record"]["catch_up"] is False


def test_missed_slot_is_not_backfilled(tmp_path):
    service, client = make_service(tmp_path)
    # App opens at 15:00: the 09:00 window is over, only the 14:00 slot is filled.
    result = service.run_scheduled_signal(now=tehran(2026, 12, 27, 15, 0))
    assert result["created"] is True
    assert result["record"]["slot"] == "14:00"
    records = service.scheduled_signals()
    assert [(r["day"], r["slot"]) for r in records] == [("2026-12-27", "14:00")]
    assert service.storage.get_scheduled_signal(GOLD18_KEY, "2026-12-27", "09:00") is None
    assert client.calls == 1
    # the next slot is announced honestly
    assert service.next_slot(now=tehran(2026, 12, 27, 15, 0)).slot == "19:00"


def test_record_has_real_price_reasons_and_forecast(tmp_path):
    service, _client = make_service(tmp_path)
    result = service.run_scheduled_signal(now=tehran(2026, 12, 27, 14, 0))
    rec = result["record"]
    bars = service.storage.get_candles(GOLD18_KEY, limit=1)
    assert rec["price"] == bars[-1].close > 0
    assert rec["data_date"] == bars[-1].date
    assert rec["action"] in {"BUY", "SELL", "HOLD"}
    assert rec["action_fa"] in {"بخر", "بفروش", "نگه دار"}
    assert rec["stale"] is False and rec["note_fa"] == ""
    assert rec["slot_label_fa"] == "۱۴:۰۰"
    assert 1 <= len(rec["reasons_fa"]) <= 3
    assert all(isinstance(r, str) and r.strip() for r in rec["reasons_fa"])
    assert any(token in " ".join(rec["reasons_fa"]) for token in ("RSI", "EMA", "SMA", "MACD", "روند", "بولینگر"))
    forecast = rec["forecast"]
    assert forecast["direction"] in {"up", "down", "flat", "insufficient"}
    assert forecast["horizon_days"] == 3
    assert forecast["message_fa"]
    if forecast["direction"] != "insufficient":
        assert forecast["expected_pct"] is not None
        assert forecast["confidence"] is not None
        assert forecast["basis_fa"] and forecast["confidence_fa"]
    # stored payload is identical to what the service returned
    stored = service.storage.get_scheduled_signal(GOLD18_KEY, "2026-12-27", "14:00")
    assert stored == rec


def test_fetch_failure_uses_last_real_price_with_an_honest_note(tmp_path):
    gold = FakeGoldClient()
    service, client = make_service(tmp_path, gold_client=gold)
    # first fetch succeeds and stores real candles
    service.sync_gold18(force=True, now=tehran(2026, 12, 26, 10, 0))
    assert client.calls == 1

    client.fail = Gold18Error("TGJU قطع است")
    result = service.run_scheduled_signal(now=tehran(2026, 12, 27, 9, 0))
    assert result["created"] is True
    assert result["stale"] is True
    rec = result["record"]
    assert rec["stale"] is True
    assert "TGJU قطع است" in rec["note_fa"]
    assert "آخرین قیمت ذخیره‌شده" in rec["note_fa"]
    assert rec["data_date"] == gold.bars[-1].date
    assert rec["price"] == gold.bars[-1].close


def test_fetch_failure_without_any_stored_data_creates_nothing(tmp_path):
    client = FakeGoldClient(fail=Gold18Error("TGJU قطع است"))
    service, _ = make_service(tmp_path, gold_client=client)
    result = service.run_scheduled_signal(now=tehran(2026, 12, 27, 9, 0))
    assert result["created"] is False
    assert result["reason"] == "no_data"
    assert "TGJU قطع است" in result["error"]
    assert service.storage.count_scheduled_signals(GOLD18_KEY) == 0
    # pending stays true during the window so the app can retry
    assert service.has_pending_slot(now=tehran(2026, 12, 27, 9, 1)) is True


def test_scheduled_signals_history_is_newest_first(tmp_path):
    service, _client = make_service(tmp_path)
    for day in ((2026, 12, 26), (2026, 12, 27)):
        for slot_hour in (9, 14, 19):
            res = service.run_scheduled_signal(now=tehran(*day, slot_hour, 0))
            assert res["created"] is True
    keys = [(r["day"], r["slot"]) for r in service.scheduled_signals()]
    assert keys == [
        ("2026-12-27", "19:00"),
        ("2026-12-27", "14:00"),
        ("2026-12-27", "09:00"),
        ("2026-12-26", "19:00"),
        ("2026-12-26", "14:00"),
        ("2026-12-26", "09:00"),
    ]
    assert len(service.scheduled_signals(limit=2)) == 2
    assert service.latest_scheduled_signal()["day"] == "2026-12-27"
    assert service.latest_scheduled_signal()["slot"] == "19:00"


# --------------------------------------------------------------------- #
# Persistent history file: last 10 signals, newest first, survives restart
# --------------------------------------------------------------------- #
def test_last_ten_signals_are_saved_in_a_file_and_survive_restart(tmp_path):
    import json

    from viro.data.signal_history import HISTORY_FILENAME, MAX_SAVED_SIGNALS

    paths = AppPaths.create(tmp_path / "data")
    settings = Settings().sanitize()
    client = FakeGoldClient()
    service = MarketService(FakeClient(), Storage(paths.db_path), settings, gold_client=client)
    history_file = paths.data_dir / HISTORY_FILENAME
    assert history_file == paths.db_path.parent / "signals_history.json"

    # 5 days x 3 slots = 15 signals
    for day in ((2026, 12, 24), (2026, 12, 25), (2026, 12, 26), (2026, 12, 27), (2026, 12, 28)):
        for hour in (9, 14, 19):
            res = service.run_scheduled_signal(now=tehran(*day, hour, 0))
            assert res["created"] is True

    # the database keeps every signal (slot de-duplication), the file keeps 10
    assert service.storage.count_scheduled_signals(GOLD18_KEY) == 15
    assert MAX_SAVED_SIGNALS == 10
    assert history_file.exists()
    payload = json.loads(history_file.read_text(encoding="utf-8"))
    assert payload["max_items"] == 10
    assert len(payload["signals"]) == 10
    saved_keys = [(r["day"], r["slot"]) for r in payload["signals"]]
    assert saved_keys == [
        ("2026-12-28", "19:00"),
        ("2026-12-28", "14:00"),
        ("2026-12-28", "09:00"),
        ("2026-12-27", "19:00"),
        ("2026-12-27", "14:00"),
        ("2026-12-27", "09:00"),
        ("2026-12-26", "19:00"),
        ("2026-12-26", "14:00"),
        ("2026-12-26", "09:00"),
        ("2026-12-25", "19:00"),
    ]
    # older ones are deleted from the file
    assert ("2026-12-24", "09:00") not in saved_keys
    assert ("2026-12-25", "14:00") not in saved_keys

    records = service.scheduled_signals()
    assert [(r["day"], r["slot"]) for r in records] == saved_keys
    assert len(service.scheduled_signals()) == 10

    # close the app and open it again: new service on the same data directory
    reopened = MarketService(FakeClient(), Storage(paths.db_path), settings, gold_client=FakeGoldClient())
    assert reopened.scheduled_signals() == records
    assert reopened.latest_scheduled_signal()["day"] == "2026-12-28"
    assert len(reopened.scheduled_signals()) == 10

    # the file path stays inside the same data dir (Linux and Windows both use Path)
    assert reopened.signal_history.path == history_file
    assert "\\" not in str(history_file.relative_to(paths.data_dir))


def test_history_file_is_seeded_from_database_and_tolerates_bad_content(tmp_path):
    paths = AppPaths.create(tmp_path / "data")
    settings = Settings().sanitize()
    service = MarketService(FakeClient(), Storage(paths.db_path), settings, gold_client=FakeGoldClient())
    history_file = service.signal_history.path
    for hour in (9, 14, 19):
        service.run_scheduled_signal(now=tehran(2026, 12, 27, hour, 0))
    assert len(service.scheduled_signals()) == 3

    # an old installation without the file: the next start seeds it from the DB
    history_file.unlink()
    reopened = MarketService(FakeClient(), Storage(paths.db_path), settings, gold_client=FakeGoldClient())
    assert history_file.exists()
    assert len(reopened.scheduled_signals()) == 3
    assert reopened.latest_scheduled_signal()["slot"] == "19:00"

    # a broken file never crashes the app; new signals rewrite it cleanly
    history_file.write_text("{not json", encoding="utf-8")
    broken = MarketService(FakeClient(), Storage(paths.db_path), settings, gold_client=FakeGoldClient())
    assert broken.scheduled_signals() == []
    res = broken.run_scheduled_signal(now=tehran(2026, 12, 28, 9, 0))
    assert res["created"] is True
    assert len(broken.scheduled_signals()) == 1

    # adding the same day+slot twice never duplicates the entry
    from viro.data.signal_history import SignalHistory

    hist = SignalHistory(tmp_path / "h.json")
    assert hist.add({"day": "2026-12-27", "slot": "09:00", "price": 1}) is True
    assert hist.add({"day": "2026-12-27", "slot": "09:00", "price": 2}) is False
    assert len(hist.load()) == 1
