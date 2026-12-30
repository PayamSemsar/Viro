"""Tests for application startup: Flet launch, CLI fallback and removed Tkinter/Qt code."""

from __future__ import annotations

import subprocess
import sys

from viro import app

ROOT = app.__file__
from pathlib import Path  # noqa: E402

ROOT = Path(ROOT).resolve().parents[1]


def _fake_build(data_dir=None):
    return object(), object(), object()


def test_missing_flet_runs_cli_with_install_hint(monkeypatch, capsys):
    monkeypatch.delenv("VIRO_GUI", raising=False)
    monkeypatch.setattr(app, "flet_available", lambda: False)
    calls: list[str] = []
    monkeypatch.setattr(app, "launch_cli", lambda data_dir: calls.append("cli") or 0)

    assert app.main(["run.py"]) == 0
    assert calls == ["cli"]
    err = capsys.readouterr().err
    assert "Flet" in err
    assert "requirements.txt" in err
    assert "CLI" in err


def test_explicit_cli_skips_flet(monkeypatch):
    monkeypatch.setattr(app, "flet_available", lambda: True)
    monkeypatch.setattr(app, "launch_flet", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not run")))
    calls: list[str] = []
    monkeypatch.setattr(app, "launch_cli", lambda data_dir: calls.append("cli") or 0)

    assert app.main(["--gui", "cli"]) == 0
    assert calls == ["cli"]


def test_gui_tk_is_invalid_and_ignored(monkeypatch, capsys):
    monkeypatch.delenv("VIRO_GUI", raising=False)
    monkeypatch.setattr(app, "flet_available", lambda: True)
    monkeypatch.setattr(app, "_build_service", _fake_build)
    calls: list[str] = []
    monkeypatch.setattr(app, "launch_flet", lambda *a, **k: calls.append("flet") or 0)
    monkeypatch.setattr(app, "launch_cli", lambda *a, **k: calls.append("cli") or 0)

    assert app.main(["--gui", "tk"]) == 0
    assert calls == ["flet"]
    err = capsys.readouterr().err
    assert "tk" in err
    assert "flet یا cli" in err


def test_viro_gui_qt_env_is_invalid_and_ignored(monkeypatch, capsys):
    monkeypatch.setenv("VIRO_GUI", "qt")
    monkeypatch.setattr(app, "flet_available", lambda: False)
    monkeypatch.setattr(app, "launch_cli", lambda *a, **k: 0)
    assert app.main([]) == 0
    err = capsys.readouterr().err
    assert "qt" in err
    assert "requirements.txt" in err


def test_flet_launch_error_falls_back_to_cli(monkeypatch, capsys):
    monkeypatch.delenv("VIRO_GUI", raising=False)
    monkeypatch.setattr(app, "flet_available", lambda: True)
    monkeypatch.setattr(app, "_build_service", _fake_build)
    monkeypatch.setattr(
        app, "launch_flet", lambda *a, **k: (_ for _ in ()).throw(app.FletLoadError("no display"))
    )
    calls: list[str] = []
    monkeypatch.setattr(app, "launch_cli", lambda data_dir: calls.append("cli") or 0)

    assert app.main(["run.py"]) == 0
    assert calls == ["cli"]
    err = capsys.readouterr().err
    assert "Flet" in err
    assert "requirements.txt" in err
    assert "CLI" in err


def test_launch_flet_wraps_unexpected_errors(monkeypatch):
    from viro.ui import flet_app

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(flet_app, "run", boom)
    try:
        app.launch_flet(object(), object(), object(), True)
    except app.FletLoadError as exc:
        assert "boom" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("FletLoadError was not raised")


def test_launch_cli_prints_status(tmp_path, capsys):
    code = app.launch_cli(str(tmp_path / "data"))
    out = capsys.readouterr().out
    assert code == 0
    assert "ویرو" in out
    assert "python -m viro.cli refresh --full" in out


def test_data_migration_error_prints_clear_fa_message_and_exits(monkeypatch, capsys):
    monkeypatch.delenv("VIRO_GUI", raising=False)
    monkeypatch.setattr(app, "flet_available", lambda: True)

    def boom(data_dir=None):
        raise app.DataMigrationError("انتقال داده‌های قدیمی ویرو ممکن نشد")

    monkeypatch.setattr(app, "_build_service", boom)
    assert app.main([]) == 1
    err = capsys.readouterr().err
    assert "انتقال داده‌های قدیمی" in err


def test_parse_args_reads_gui_option():
    data_dir, auto_refresh, gui = app._parse_args(
        ["run.py", "--data-dir", "/tmp/d", "--no-refresh", "--gui", "flet"]
    )
    assert data_dir == "/tmp/d"
    assert auto_refresh is False
    assert gui == "flet"


def test_cli_and_backend_selection_do_not_import_qt_or_tk():
    code = (
        "import sys, viro.app, viro.cli, viro.backend\n"
        "from viro.backend import select_backend\n"
        "assert select_backend(env={'VIRO_GUI': 'cli'}, flet_ok=True) == 'cli'\n"
        "assert select_backend(env={'VIRO_GUI': 'qt'}, flet_ok=True) == 'flet'\n"
        "loaded = [m for m in sys.modules if m.split('.')[0] in ('PySide6', 'shiboken6', 'tkinter')]\n"
        "assert not loaded, loaded\n"
        "print('clean')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "clean" in result.stdout


def test_no_qt_or_tkinter_dependency_remains_in_code_or_requirements():
    files = [ROOT / "requirements.txt", *sorted((ROOT / "viro").rglob("*.py"))]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "PySide6" not in text, path
        assert "pyside6" not in text.lower(), path
        assert "shiboken" not in text.lower(), path
        assert "QApplication" not in text, path
        assert "tkinter" not in text.lower(), path
        assert "import tk" not in text, path
    for removed in (
        ROOT / "viro" / "ui" / "tk_app.py",
        ROOT / "viro" / "ui" / "tk_charts.py",
        ROOT / "viro" / "ui" / "app.py",
        ROOT / "viro" / "ui" / "charts.py",
        ROOT / "viro" / "ui" / "theme.py",
        ROOT / "viro" / "ui" / "workers.py",
        ROOT / "tests" / "test_tk_app.py",
    ):
        assert not removed.exists(), removed
    assert not (ROOT / "docs" / "screenshots").exists()
