"""Tests for settings and configuration handling."""

from __future__ import annotations

import pytest

from viro.config import (
    DEFAULT_WEIGHTS,
    INDICATOR_KEYS,
    AppPaths,
    Settings,
    default_data_dir,
)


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
