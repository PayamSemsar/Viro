"""Application configuration, paths and persisted settings."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "Viro"
APP_NAME_FA = "ویرو"
APP_VERSION = "1.0.0"
APP_TAGLINE = "سیگنال‌دهی خصوصی صندوق‌های طلای بورس ایران"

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


def default_data_dir() -> Path:
    """Return the per-user data directory (overridable with VIRO_DATA_DIR)."""
    env = os.environ.get("VIRO_DATA_DIR")
    if env:
        return Path(env).expanduser()
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "Viro"
    return Path.home() / ".viro"


@dataclass
class AppPaths:
    data_dir: Path
    db_path: Path
    settings_path: Path
    log_path: Path

    @classmethod
    def create(cls, data_dir: Path | None = None) -> "AppPaths":
        base = Path(data_dir) if data_dir is not None else default_data_dir()
        base.mkdir(parents=True, exist_ok=True)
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
