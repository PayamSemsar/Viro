"""Core data models shared by data, signal and UI layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Candle:
    """One daily (or intraday) OHLCV bar. Prices are in rials."""

    date: str  # ISO date, e.g. "2026-12-20"
    open: float
    high: float
    low: float
    close: float
    last: float = 0.0
    yesterday: float = 0.0
    volume: float = 0.0
    value: float = 0.0
    trades: float = 0.0

    def __post_init__(self) -> None:
        # Defensive cleaning: negative / NaN values become 0.
        for name in ("open", "high", "low", "close", "last", "yesterday", "volume", "value", "trades"):
            v = getattr(self, name)
            try:
                f = float(v)
            except (TypeError, ValueError):
                f = 0.0
            if f != f or f < 0:
                f = 0.0
            setattr(self, name, f)


@dataclass
class Fund:
    """A gold ETF tracked by Viro."""

    ins_code: str
    symbol: str  # Persian ticker, e.g. "عیار"
    name: str  # full Persian fund name
    latin_symbol: str = ""
    resolved: bool = True  # False when the TSETMC insCode is not known yet


@dataclass
class FundQuote:
    """Latest market snapshot of one fund (as shown in the list)."""

    ins_code: str
    symbol: str
    name: str
    price: float = 0.0  # آخرین قیمت / قیمت پایانی
    close: float = 0.0
    change_pct: Optional[float] = None
    nav: Optional[float] = None
    bubble_pct: Optional[float] = None
    volume: float = 0.0
    value: float = 0.0
    date: str = ""
    updated_at: str = ""
    action: Optional[str] = None  # BUY / SELL / HOLD
    score: Optional[float] = None
    confidence: Optional[float] = None
    error: Optional[str] = None


@dataclass
class Gold18Quote:
    """Latest snapshot of the 18-karat gold price per gram (rials)."""

    price: float = 0.0  # rials per gram
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    change_abs: float = 0.0
    change_pct: Optional[float] = None
    date: str = ""  # date of the last TGJU row
    fetched_at: str = ""  # when our app last fetched TGJU successfully
    source: str = "TGJU"
    error: Optional[str] = None


@dataclass
class Vote:
    """One indicator's opinion."""

    indicator: str
    label_fa: str
    score: float  # [-1, +1]; +1 = strong buy, -1 = strong sell
    weight: float  # normalized weight used in the final score
    contribution: float  # weight * score
    reason_fa: str
    details: dict = field(default_factory=dict)


@dataclass
class Reason:
    """A human-readable reason behind the final signal."""

    indicator: str
    label_fa: str
    text_fa: str
    contribution: float
    score: float


@dataclass
class SignalResult:
    symbol: str
    ins_code: str
    action: str  # "BUY" | "SELL" | "HOLD"
    action_fa: str  # "خرید" | "فروش" | "نگه دار"
    score: float  # weighted score in [-1, +1]
    confidence: float  # 0..100
    reasons: list[Reason] = field(default_factory=list)
    votes: list[Vote] = field(default_factory=list)
    price: float = 0.0
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    atr: Optional[float] = None
    market_open: bool = True
    as_of: str = ""  # ISO datetime of computation
    data_date: str = ""  # date of the last candle used
    summary_fa: str = ""
    buy_votes: int = 0
    sell_votes: int = 0
    neutral_votes: int = 0
    market_note_fa: str = ""

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "ins_code": self.ins_code,
            "action": self.action,
            "action_fa": self.action_fa,
            "score": round(self.score, 4),
            "confidence": round(self.confidence, 1),
            "price": self.price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "atr": self.atr,
            "market_open": self.market_open,
            "as_of": self.as_of,
            "data_date": self.data_date,
            "summary_fa": self.summary_fa,
            "market_note_fa": self.market_note_fa,
            "buy_votes": self.buy_votes,
            "sell_votes": self.sell_votes,
            "neutral_votes": self.neutral_votes,
            "reasons": [
                {
                    "indicator": r.indicator,
                    "label_fa": r.label_fa,
                    "text_fa": r.text_fa,
                    "contribution": round(r.contribution, 4),
                    "score": round(r.score, 3),
                }
                for r in self.reasons
            ],
            "votes": [
                {
                    "indicator": v.indicator,
                    "label_fa": v.label_fa,
                    "score": round(v.score, 3),
                    "weight": round(v.weight, 4),
                    "contribution": round(v.contribution, 4),
                    "reason_fa": v.reason_fa,
                }
                for v in self.votes
            ],
        }
