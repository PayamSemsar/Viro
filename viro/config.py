"""Application configuration, paths and persisted settings."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "Viro"
APP_NAME_FA = "ویرو"
APP_VERSION = "1.0.0"
APP_TAGLINE = "قیمت و سیگنال طلای ۱۸ عیار"

# Keys of the indicators that take part in the weighted score.
INDICATOR_KEYS: tuple[str, ...] = (
    "sma",
    "ema",
    "rsi",
    "macd",
    "bollinger",
    "stochastic",
    "trend",
    "support_resistance",
    "volume",
    "nav",
    "atr",
)

INDICATOR_LABELS_FA: dict[str, str] = {
    "sma": "میانگین متحرک ساده (SMA)",
    "ema": "میانگین متحرک نمایی (EMA)",
    "rsi": "شاخص قدرت نسبی (RSI)",
    "macd": "مکدی (MACD)",
    "bollinger": "باند بولینگر",
    "stochastic": "استوکاستیک",
    "trend": "تشخیص روند",
    "support_resistance": "حمایت و مقاومت",
    "volume": "حجم نسبی",
    "nav": "حباب NAV",
    "atr": "نوسان (ATR)",
}

DEFAULT_WEIGHTS: dict[str, float] = {
    "sma": 0.12,
    "ema": 0.12,
    "rsi": 0.08,
    "macd": 0.16,
    "bollinger": 0.06,
    "stochastic": 0.05,
    "trend": 0.16,
    "support_resistance": 0.07,
    "volume": 0.05,
    "nav": 0.07,
    "atr": 0.06,
}

DEFAULT_BUY_THRESHOLD = 0.20
DEFAULT_SELL_THRESHOLD = -0.20


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR_NAME = "data"

# Files from the old per-user folder that are moved into the project data folder once.
LEGACY_DATA_FILES: tuple[str, ...] = (
    "viro.db",
    "viro.db-wal",
    "viro.db-shm",
    "settings.json",
    "signals_history.json",
)


class DataMigrationError(RuntimeError):
    """Old Viro data could not be moved into the project data folder."""


def default_data_dir() -> Path:
    """Return the data folder next to the app source (overridable with VIRO_DATA_DIR)."""
    env = os.environ.get("VIRO_DATA_DIR")
    if env:
        return Path(env).expanduser()
    return PROJECT_ROOT / DATA_DIR_NAME


def legacy_data_dir() -> Path:
    """Return the old per-user data folder used by earlier Viro versions."""
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "Viro"
    return Path.home() / ".viro"


def migrate_legacy_data(
    legacy: Path | None = None, target: Path | None = None
) -> list[Path]:
    """Move the old per-user data files into the project data folder once.

    Files are moved (not copied) and the old files are removed from the legacy
    folder. If the target folder already holds Viro data, nothing is touched.
    Raises ``DataMigrationError`` with a clear Persian message on failure.
    """
    legacy_dir = Path(legacy) if legacy is not None else legacy_data_dir()
    target_dir = Path(target) if target is not None else default_data_dir()
    if not legacy_dir.is_dir():
        return []
    sources = [legacy_dir / name for name in LEGACY_DATA_FILES if (legacy_dir / name).is_file()]
    if not sources:
        return []
    try:
        if legacy_dir.resolve() == target_dir.resolve():
            return []
    except OSError:
        pass
    if target_dir.is_dir() and any((target_dir / name).exists() for name in LEGACY_DATA_FILES):
        # The project data folder already has data; keep both folders as they are.
        return []
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DataMigrationError(
            f"ساخت پوشه داده «{target_dir}» ممکن نشد: {exc}. "
            "دسترسی نوشتن در پوشه برنامه را بررسی کنید."
        ) from exc
    moved: list[Path] = []
    try:
        for src in sources:
            dst = target_dir / src.name
            shutil.move(str(src), str(dst))
            moved.append(dst)
    except OSError as exc:
        # Put back any file that was already moved so the data does not split in two.
        for dst in moved:
            try:
                shutil.move(str(dst), str(legacy_dir / dst.name))
            except OSError:
                pass
        raise DataMigrationError(
            f"انتقال داده‌های قدیمی ویرو از «{legacy_dir}» به «{target_dir}» ممکن نشد: {exc}. "
            "دسترسی نوشتن پوشه را بررسی کنید یا فایل‌ها را دستی منتقل کنید."
        ) from exc
    try:
        legacy_dir.rmdir()  # only removes the old folder when it is empty
    except OSError:
        pass
    return moved


@dataclass
class AppPaths:
    data_dir: Path
    db_path: Path
    settings_path: Path
    log_path: Path

    @classmethod
    def create(cls, data_dir: Path | None = None) -> "AppPaths":
        if data_dir is not None:
            base = Path(data_dir)
        else:
            base = default_data_dir()
            if not os.environ.get("VIRO_DATA_DIR"):
                migrate_legacy_data(target=base)
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise DataMigrationError(
                f"ساخت پوشه داده «{base}» ممکن نشد: {exc}. "
                "دسترسی نوشتن در پوشه برنامه را بررسی کنید."
            ) from exc
        return cls(
            data_dir=base,
            db_path=base / "viro.db",
            settings_path=base / "settings.json",
            log_path=base / "viro.log",
        )


@dataclass
class Settings:
    """User-adjustable settings. Saved as JSON in the data directory."""

    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    buy_threshold: float = DEFAULT_BUY_THRESHOLD
    sell_threshold: float = DEFAULT_SELL_THRESHOLD
    refresh_interval_sec: int = 60
    auto_refresh: bool = True
    notifications: bool = True
    history_days: int = 500
    backtest_days: int = 365
    initial_capital: float = 1_000_000_000.0  # rials (100 million toman)
    fee_bps: float = 15.0  # per side, 0.15%
    slippage_bps: float = 5.0  # per side, 0.05%
    chart_bars: int = 90
    holidays: list[int] = field(default_factory=list)  # yyyymmdd of market holidays

    def normalized_weights(self) -> dict[str, float]:
        """Clamp weights to >= 0 and normalize to sum 1. Falls back to defaults."""
        clean: dict[str, float] = {}
        for key in INDICATOR_KEYS:
            try:
                value = float(self.weights.get(key, DEFAULT_WEIGHTS[key]))
            except (TypeError, ValueError):
                value = DEFAULT_WEIGHTS[key]
            if value != value or value < 0:  # NaN or negative
                value = 0.0
            clean[key] = value
        total = sum(clean.values())
        if total <= 0:
            return dict(DEFAULT_WEIGHTS)
        return {k: v / total for k, v in clean.items()}

    def sanitize(self) -> "Settings":
        """Return a valid copy with all fields clamped to safe ranges."""
        self.weights = self.normalized_weights()
        self.buy_threshold = _clamp(_to_float(self.buy_threshold, DEFAULT_BUY_THRESHOLD), 0.02, 0.95)
        self.sell_threshold = _clamp(_to_float(self.sell_threshold, DEFAULT_SELL_THRESHOLD), -0.95, -0.02)
        self.refresh_interval_sec = int(_clamp(_to_float(self.refresh_interval_sec, 60), 15, 3600))
        self.auto_refresh = bool(self.auto_refresh)
        self.notifications = bool(self.notifications)
        self.history_days = int(_clamp(_to_float(self.history_days, 500), 60, 5000))
        self.backtest_days = int(_clamp(_to_float(self.backtest_days, 365), 60, 5000))
        self.initial_capital = _clamp(_to_float(self.initial_capital, 1_000_000_000.0), 1_000_000.0, 1e15)
        self.fee_bps = _clamp(_to_float(self.fee_bps, 15.0), 0.0, 500.0)
        self.slippage_bps = _clamp(_to_float(self.slippage_bps, 5.0), 0.0, 500.0)
        self.chart_bars = int(_clamp(_to_float(self.chart_bars, 90), 30, 400))
        holidays: list[int] = []
        for h in self.holidays or []:
            try:
                v = int(h)
            except (TypeError, ValueError):
                continue
            if 20000101 <= v <= 22001231:
                holidays.append(v)
        self.holidays = sorted(set(holidays))
        return self

    def save(self, path: Path) -> None:
        payload = asdict(self)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "Settings":
        """Load settings; corrupted or missing files fall back to defaults."""
        if not path.exists():
            return cls().sanitize()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls().sanitize()
        if not isinstance(raw, dict):
            return cls().sanitize()
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        data = {k: v for k, v in raw.items() if k in known}
        if isinstance(data.get("weights"), dict):
            weights = dict(DEFAULT_WEIGHTS)
            for key in INDICATOR_KEYS:
                if key in data["weights"]:
                    weights[key] = data["weights"][key]
            data["weights"] = weights
        else:
            data.pop("weights", None)
        try:
            return cls(**data).sanitize()
        except (TypeError, ValueError):
            return cls().sanitize()


def _to_float(value: object, default: float) -> float:
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if f != f or f in (float("inf"), float("-inf")):
        return default
    return f


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
