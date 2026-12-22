#!/usr/bin/env python3
"""Launcher for Viro: starts the desktop application."""

from __future__ import annotations

import sys


def main() -> int:
    try:
        from viro.app import main as run_app
    except ImportError as exc:  # pragma: no cover - depends on environment
        print("وابستگی‌های برنامه نصب نشده‌اند:", exc)
        print("ابتدا اجرا کنید: pip install -r requirements.txt")
        return 1
    return run_app(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
