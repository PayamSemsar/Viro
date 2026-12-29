"""Tests for UI backend selection (Flet or CLI)."""

from __future__ import annotations

from viro import backend


def test_valid_backends_are_flet_and_cli():
    assert backend.VALID_BACKENDS == ("flet", "cli")
    assert backend.normalize_backend_choice("flet") == "flet"
    assert backend.normalize_backend_choice(" CLI ") == "cli"
    assert backend.normalize_backend_choice("qt") is None
    assert backend.normalize_backend_choice("tk") is None
    assert backend.normalize_backend_choice("") is None
    assert backend.normalize_backend_choice(None) is None


def test_flet_available_returns_bool():
    assert isinstance(backend.flet_available(), bool)


def test_select_backend_explicit_cli_always_wins():
    assert backend.select_backend("cli", flet_ok=True) == "cli"
    assert backend.select_backend("cli", flet_ok=False) == "cli"
    assert backend.select_backend(None, env={"VIRO_GUI": "cli"}, flet_ok=True) == "cli"


def test_select_backend_explicit_flet_falls_back_when_missing():
    assert backend.select_backend("flet", flet_ok=True) == "flet"
    assert backend.select_backend("flet", flet_ok=False) == "cli"


def test_select_backend_auto_prefers_flet_then_cli():
    assert backend.select_backend(None, env={}, flet_ok=True) == "flet"
    assert backend.select_backend(None, env={}, flet_ok=False) == "cli"
    assert backend.select_backend(None, env={"VIRO_GUI": "flet"}, flet_ok=True) == "flet"


def test_select_backend_ignores_unknown_and_removed_values():
    assert backend.select_backend("qt", flet_ok=True) == "flet"
    assert backend.select_backend("tk", flet_ok=True) == "flet"
    assert backend.select_backend("qt", flet_ok=False) == "cli"
    assert backend.select_backend("nonsense", flet_ok=True) == "flet"
    assert backend.select_backend("auto", flet_ok=False) == "cli"
