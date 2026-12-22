"""Application entry point for the Viro desktop app.

Run with:  python -m viro   (or python run.py)
Options:   --data-dir PATH   use a custom data directory
           --no-refresh     do not fetch data on startup
"""

from __future__ import annotations

import logging
import sys
from typing import Optional

from .config import APP_NAME_FA, APP_VERSION, AppPaths, Settings


def _parse_args(argv: list[str]) -> tuple[Optional[str], bool]:
    data_dir: Optional[str] = None
    auto_refresh = True
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg == "--data-dir" and i + 1 < len(argv):
            data_dir = argv[i + 1]
            i += 2
            continue
        if arg == "--no-refresh":
            auto_refresh = False
        i += 1
    return data_dir, auto_refresh


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv if argv is None else argv)
    data_dir, auto_refresh = _parse_args(args)

    from PySide6.QtWidgets import QApplication

    from .data.service import MarketService
    from .data.storage import Storage
    from .data.tsetmc import TsetmcClient
    from .ui.app import MainWindow
    from .ui.theme import apply_theme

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

    app = QApplication(args[:1] or ["viro"])
    app.setApplicationName("Viro")
    app.setApplicationDisplayName(f"{APP_NAME_FA} {APP_VERSION}")
    app.setOrganizationName("Viro")
    apply_theme(app)

    window = MainWindow(service, paths, settings)
    window.show()
    if auto_refresh:
        # Non-blocking: the window is usable while data is being fetched.
        window.start_refresh(full=False)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
