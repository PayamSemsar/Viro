"""Application entry point for the Viro desktop app.

Run with:  python -m viro   (or python run.py)
Options:   --data-dir PATH   use a custom data directory
           --no-refresh     do not fetch data on startup
           --gui flet|cli   force the Flet interface or CLI mode

The graphical interface is Flet. If Flet is not installed, Viro prints a
clear message (``pip install -r requirements.txt``) and runs in CLI mode.
``VIRO_GUI=flet|cli`` works as an alternative to ``--gui``.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Optional

from .backend import (
    BACKEND_CLI,
    BACKEND_FLET,
    flet_available,
    normalize_backend_choice,
    select_backend,
)
from .config import AppPaths, DataMigrationError, Settings

FLET_INSTALL_HINT = (
    "Flet نصب نیست. این بسته‌ها را نصب کنید: pip install -r requirements.txt "
    '(یا pip install "flet[desktop]")'
)


class FletLoadError(RuntimeError):
    """Flet could not be imported or started."""


def _parse_args(argv: list[str]) -> tuple[Optional[str], bool, Optional[str]]:
    data_dir: Optional[str] = None
    auto_refresh = True
    gui: Optional[str] = None
    # Accept both sys.argv style (program name first) and plain option lists.
    i = 0 if argv and argv[0].startswith("-") else 1
    while i < len(argv):
        arg = argv[i]
        if arg == "--data-dir" and i + 1 < len(argv):
            data_dir = argv[i + 1]
            i += 2
            continue
        if arg == "--gui" and i + 1 < len(argv):
            gui = argv[i + 1]
            i += 2
            continue
        if arg == "--no-refresh":
            auto_refresh = False
        i += 1
    return data_dir, auto_refresh, gui


def _build_service(data_dir: Optional[str]):
    from .data.service import MarketService
    from .data.storage import Storage
    from .data.tsetmc import TsetmcClient

    paths = AppPaths.create(data_dir)
    logging.basicConfig(
        filename=str(paths.log_path),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = Settings.load(paths.settings_path)
    storage = Storage(paths.db_path)
    client = TsetmcClient(timeout=15.0, retries=2, backoff=0.8)
    service = MarketService(client, storage, settings)
    return service, paths, settings


def launch_flet(service, paths, settings, auto_refresh: bool) -> int:
    try:
        from .ui import flet_app
    except Exception as exc:
        raise FletLoadError(f"{type(exc).__name__}: {exc}") from exc
    try:
        return flet_app.run(service, paths, settings, auto_refresh=auto_refresh)
    except FletLoadError:
        raise
    except Exception as exc:
        raise FletLoadError(f"{type(exc).__name__}: {exc}") from exc


def launch_cli(data_dir: Optional[str]) -> int:
    from . import cli

    argv = ["status"]
    if data_dir:
        argv += ["--data-dir", data_dir]
    code = cli.main(argv)
    print("\nحالت CLI فعال است. برای کار با خط فرمان:")
    print("  python -m viro.cli refresh --full")
    print("  python -m viro.cli signal --symbol عیار")
    print("  python -m viro.cli backtest --symbol عیار --days 365 --tune")
    return int(code)


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv if argv is None else argv)
    data_dir, auto_refresh, gui = _parse_args(args)

    raw_choice = gui if gui is not None else os.environ.get("VIRO_GUI", "")
    explicit = normalize_backend_choice(raw_choice)
    if str(raw_choice).strip() and explicit is None:
        print(
            f"مقدار رابط نامعتبر است: {raw_choice!r}. مقدار معتبر فقط flet یا cli است. "
            "انتخاب خودکار انجام می‌شود.",
            file=sys.stderr,
        )

    has_flet = flet_available()
    backend = select_backend(gui, flet_ok=has_flet)

    if backend == BACKEND_CLI:
        if explicit != BACKEND_CLI and not has_flet:
            print(FLET_INSTALL_HINT, file=sys.stderr)
            print("فعلاً حالت CLI اجرا می‌شود.", file=sys.stderr)
        return launch_cli(data_dir)

    try:
        service, paths, settings = _build_service(data_dir)
    except DataMigrationError as exc:
        print(f"خطا: {exc}", file=sys.stderr)
        return 1
    try:
        return launch_flet(service, paths, settings, auto_refresh)
    except FletLoadError as exc:
        print(f"رابط Flet اجرا نشد ({exc}).", file=sys.stderr)
        print(FLET_INSTALL_HINT, file=sys.stderr)
        print("فعلاً حالت CLI اجرا می‌شود.", file=sys.stderr)
        return launch_cli(data_dir)


if __name__ == "__main__":
    raise SystemExit(main())
