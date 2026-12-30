"""Tests for settings and configuration handling."""

from __future__ import annotations

from pathlib import Path

import pytest

import viro.config as config
from viro.config import (
    DEFAULT_WEIGHTS,
    INDICATOR_KEYS,
    AppPaths,
    DataMigrationError,
    Settings,
    default_data_dir,
    legacy_data_dir,
    migrate_legacy_data,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_default_weights_cover_all_indicators_and_sum_to_one():
    assert set(DEFAULT_WEIGHTS) == set(INDICATOR_KEYS)
    s = Settings()
    weights = s.normalized_weights()
    assert abs(sum(weights.values()) - 1.0) < 1e-9
    assert all(w >= 0 for w in weights.values())


def test_normalized_weights_handles_bad_values():
    s = Settings(weights={k: -1 for k in INDICATOR_KEYS})
    assert s.normalized_weights() == DEFAULT_WEIGHTS
    # Missing keys fall back to defaults; bad values too.
    s2 = Settings(weights={"nav": 3.0, "sma": 1.0, "rsi": "bad"})  # type: ignore[dict-item]
    w = s2.normalized_weights()
    assert abs(sum(w.values()) - 1.0) < 1e-9
    assert w["nav"] / w["sma"] == pytest.approx(3.0)
    total = 3.0 + 1.0 + sum(DEFAULT_WEIGHTS[k] for k in INDICATOR_KEYS if k not in ("nav", "sma"))
    assert w["rsi"] == pytest.approx(DEFAULT_WEIGHTS["rsi"] / total)
    assert w["nav"] == pytest.approx(3.0 / total)
    assert w["sma"] == pytest.approx(1.0 / total)


def test_sanitize_clamps_values():
    s = Settings(
        buy_threshold=5,
        sell_threshold=1,
        refresh_interval_sec=1,
        history_days=10,
        fee_bps=-50,
        holidays=[20261219, "bad", 18000101, "20261220"],
    ).sanitize()
    assert s.buy_threshold == 0.95
    assert s.sell_threshold == -0.02
    assert s.refresh_interval_sec == 15
    assert s.history_days == 60
    assert s.fee_bps == 0.0
    assert s.holidays == [20261219, 20261220]


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings(buy_threshold=0.3, sell_threshold=-0.25, refresh_interval_sec=120, holidays=[20261219])
    s.weights["nav"] = 0.5
    s.save(path)
    loaded = Settings.load(path)
    assert loaded.buy_threshold == 0.3
    assert loaded.sell_threshold == -0.25
    assert loaded.refresh_interval_sec == 120
    assert loaded.holidays == [20261219]
    # Sanitizing normalizes weights: nav keeps its relative share and all weights sum to 1.
    assert loaded.weights["nav"] > 0.3
    assert abs(sum(loaded.weights.values()) - 1.0) < 1e-9
    original_total = sum(s.weights[k] for k in INDICATOR_KEYS)
    assert loaded.weights["nav"] == pytest.approx(0.5 / original_total)


def test_load_corrupted_or_missing_returns_defaults(tmp_path):
    missing = tmp_path / "nope.json"
    assert Settings.load(missing).buy_threshold == Settings().buy_threshold
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert Settings.load(bad).refresh_interval_sec == 60
    bad.write_text('["a list"]', encoding="utf-8")
    assert Settings.load(bad).refresh_interval_sec == 60
    bad.write_text('{"unknown": 1, "buy_threshold": "oops"}', encoding="utf-8")
    loaded = Settings.load(bad)
    assert loaded.buy_threshold == Settings().buy_threshold


def test_app_paths_creates_directory(tmp_path):
    paths = AppPaths.create(tmp_path / "virodata")
    assert paths.data_dir.exists()
    assert paths.db_path.name == "viro.db"
    assert paths.settings_path.name == "settings.json"


def test_default_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("VIRO_DATA_DIR", str(tmp_path / "custom"))
    assert default_data_dir() == tmp_path / "custom"


def test_default_data_dir_is_data_folder_next_to_source(monkeypatch, tmp_path):
    monkeypatch.delenv("VIRO_DATA_DIR", raising=False)
    # The path is relative to the program, not to the current working folder.
    monkeypatch.chdir(tmp_path)
    assert default_data_dir() == PROJECT_ROOT / "data"
    assert default_data_dir().is_absolute()


def test_legacy_data_dir_on_linux_is_home_dot_viro(monkeypatch, tmp_path):
    monkeypatch.setattr(config.sys, "platform", "linux")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert legacy_data_dir() == tmp_path / ".viro"


def test_legacy_data_dir_on_windows_is_localappdata_viro(monkeypatch, tmp_path):
    monkeypatch.setattr(config.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert legacy_data_dir() == tmp_path / "Viro"


def test_migrate_legacy_data_moves_db_settings_and_history(tmp_path):
    legacy = tmp_path / "home" / ".viro"
    target = tmp_path / "project" / "data"
    legacy.mkdir(parents=True)
    (legacy / "viro.db").write_bytes(b"db-bytes")
    (legacy / "viro.db-wal").write_bytes(b"wal-bytes")
    (legacy / "settings.json").write_text('{"buy_threshold": 0.3}', encoding="utf-8")
    (legacy / "signals_history.json").write_text('{"signals": []}', encoding="utf-8")

    moved = migrate_legacy_data(legacy, target)

    assert sorted(p.name for p in moved) == ["settings.json", "signals_history.json", "viro.db", "viro.db-wal"]
    assert (target / "viro.db").read_bytes() == b"db-bytes"
    assert (target / "viro.db-wal").read_bytes() == b"wal-bytes"
    assert "0.3" in (target / "settings.json").read_text(encoding="utf-8")
    assert "signals" in (target / "signals_history.json").read_text(encoding="utf-8")
    # Data is moved, not copied: the old files and the empty old folder are gone.
    assert not (legacy / "viro.db").exists()
    assert not (legacy / "settings.json").exists()
    assert not (legacy / "signals_history.json").exists()
    assert not legacy.exists()


def test_migrate_legacy_data_keeps_existing_target_data(tmp_path):
    legacy = tmp_path / "old"
    target = tmp_path / "data"
    legacy.mkdir()
    target.mkdir()
    (legacy / "viro.db").write_bytes(b"old-db")
    (legacy / "settings.json").write_text('{"buy_threshold": 0.1}', encoding="utf-8")
    (target / "viro.db").write_bytes(b"new-db")

    assert migrate_legacy_data(legacy, target) == []

    assert (target / "viro.db").read_bytes() == b"new-db"
    assert not (target / "settings.json").exists()
    assert (legacy / "viro.db").read_bytes() == b"old-db"
    assert (legacy / "settings.json").exists()


def test_migrate_legacy_data_without_old_folder_does_nothing(tmp_path):
    target = tmp_path / "data"
    assert migrate_legacy_data(tmp_path / "missing", target) == []
    assert not target.exists()


def test_migrate_legacy_data_failure_raises_clear_persian_error(tmp_path, monkeypatch):
    legacy = tmp_path / "old"
    target = tmp_path / "data"
    legacy.mkdir()
    (legacy / "viro.db").write_bytes(b"db")

    def fail(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(config.shutil, "move", fail)
    with pytest.raises(DataMigrationError) as info:
        migrate_legacy_data(legacy, target)
    message = str(info.value)
    assert "انتقال" in message
    assert "ممکن نشد" in message
    assert str(legacy) in message
    assert str(target) in message
    assert "disk full" in message
    assert (legacy / "viro.db").exists()


def test_app_paths_default_migrates_legacy_into_project_data(monkeypatch, tmp_path):
    target = tmp_path / "data"
    legacy = tmp_path / "old"
    legacy.mkdir()
    (legacy / "viro.db").write_bytes(b"db")
    (legacy / "signals_history.json").write_text("[]", encoding="utf-8")
    monkeypatch.delenv("VIRO_DATA_DIR", raising=False)
    monkeypatch.setattr(config, "default_data_dir", lambda: target)
    monkeypatch.setattr(config, "legacy_data_dir", lambda: legacy)

    paths = AppPaths.create()

    assert paths.data_dir == target
    assert paths.db_path == target / "viro.db"
    assert (target / "viro.db").read_bytes() == b"db"
    assert (target / "signals_history.json").exists()
    assert not (legacy / "viro.db").exists()


def test_app_paths_explicit_or_env_dir_does_not_migrate(monkeypatch, tmp_path):
    legacy = tmp_path / "old"
    legacy.mkdir()
    (legacy / "viro.db").write_bytes(b"old")
    monkeypatch.setattr(config, "legacy_data_dir", lambda: legacy)

    explicit = tmp_path / "explicit"
    AppPaths.create(explicit)
    assert not (explicit / "viro.db").exists()
    assert (legacy / "viro.db").exists()

    env_dir = tmp_path / "envdata"
    monkeypatch.setenv("VIRO_DATA_DIR", str(env_dir))
    paths = AppPaths.create()
    assert paths.data_dir == env_dir
    assert not (env_dir / "viro.db").exists()
    assert (legacy / "viro.db").exists()
