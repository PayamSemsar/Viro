"""Choose the user interface backend (Flet or CLI).

Viro's graphical interface is Flet (Flutter rendering). When Flet is not
installed the program falls back to CLI mode.
"""

from __future__ import annotations

import os
from typing import Mapping, Optional

BACKEND_FLET = "flet"
BACKEND_CLI = "cli"
VALID_BACKENDS = (BACKEND_FLET, BACKEND_CLI)


def flet_available() -> bool:
    """Check if Flet can be imported (does not open a window or download anything)."""
    try:
        import flet  # noqa: F401
        import flet.canvas  # noqa: F401
    except Exception:
        return False
    return True


def normalize_backend_choice(raw: object) -> Optional[str]:
    """Return a valid backend name, or None for auto/invalid values."""
    choice = str(raw or "").strip().lower()
    if choice in VALID_BACKENDS:
        return choice
    return None


def select_backend(
    requested: Optional[str] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    flet_ok: Optional[bool] = None,
) -> str:
    """Pick the UI backend: ``flet`` or ``cli``.

    Priority:
    1. explicit ``requested`` value or the ``VIRO_GUI`` environment variable
       (only ``flet`` and ``cli`` are valid; anything else is ignored)
    2. Flet available -> Flet
    3. CLI
    """
    source = os.environ if env is None else env
    raw = requested if requested is not None else source.get("VIRO_GUI", "")
    choice = normalize_backend_choice(raw)

    if choice == BACKEND_CLI:
        return BACKEND_CLI
    has_flet = flet_available() if flet_ok is None else flet_ok
    if choice == BACKEND_FLET:
        return BACKEND_FLET if has_flet else BACKEND_CLI
    return BACKEND_FLET if has_flet else BACKEND_CLI


if __name__ == "__main__":  # pragma: no cover - helper for scripts
    print(select_backend())
