"""SQLite storage for funds, daily candles, NAV, signals and intraday bars."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional, Sequence

from ..models import Candle, Fund, SignalResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS funds (
    symbol TEXT PRIMARY KEY,
    ins_code TEXT,
    latin_symbol TEXT DEFAULT '',
    name TEXT DEFAULT '',
    resolved INTEGER NOT NULL DEFAULT 0,
    catalog_order INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS candles (
    ins_code TEXT NOT NULL,
    date TEXT NOT NULL,
    open REAL NOT NULL DEFAULT 0,
    high REAL NOT NULL DEFAULT 0,
    low REAL NOT NULL DEFAULT 0,
    close REAL NOT NULL DEFAULT 0,
    last REAL NOT NULL DEFAULT 0,
    yesterday REAL NOT NULL DEFAULT 0,
    volume REAL NOT NULL DEFAULT 0,
    value REAL NOT NULL DEFAULT 0,
    trades REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (ins_code, date)
);
CREATE TABLE IF NOT EXISTS nav (
    ins_code TEXT NOT NULL,
    date TEXT NOT NULL,
    nav REAL NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (ins_code, date)
);
CREATE TABLE IF NOT EXISTS signals (
    ins_code TEXT NOT NULL,
    date TEXT NOT NULL,
    computed_at TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT 'HOLD',
    score REAL NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 0,
    price REAL NOT NULL DEFAULT 0,
    market_open INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (ins_code, date)
);
CREATE TABLE IF NOT EXISTS scheduled_signals (
    ins_code TEXT NOT NULL,
    day TEXT NOT NULL,
    slot TEXT NOT NULL,
    due_at TEXT NOT NULL DEFAULT '',
    computed_at TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT 'HOLD',
    price REAL NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (ins_code, day, slot)
);
CREATE TABLE IF NOT EXISTS intraday (
    ins_code TEXT NOT NULL,
    date TEXT NOT NULL,
    time TEXT NOT NULL,
    price REAL NOT NULL DEFAULT 0,
    volume REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (ins_code, date, time)
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_candles_date ON candles (date);
CREATE INDEX IF NOT EXISTS idx_scheduled_day ON scheduled_signals (ins_code, day DESC, slot DESC);
"""


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Storage:
    """Thread-safe (connection-per-call) SQLite wrapper."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.db_path, timeout=20.0)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    # -- funds ----------------------------------------------------------- #
    def upsert_fund(
        self,
        symbol: str,
        ins_code: Optional[str],
        name: str,
        latin_symbol: str = "",
        resolved: bool = False,
        catalog_order: int = 0,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO funds (symbol, ins_code, latin_symbol, name, resolved, catalog_order, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    ins_code = COALESCE(excluded.ins_code, funds.ins_code),
                    latin_symbol = excluded.latin_symbol,
                    name = CASE WHEN excluded.name <> '' THEN excluded.name ELSE funds.name END,
                    resolved = excluded.resolved,
                    catalog_order = excluded.catalog_order,
                    updated_at = excluded.updated_at
                """,
                (symbol, ins_code, latin_symbol, name, 1 if resolved else 0, catalog_order, _now_iso()),
            )

    def list_funds(self) -> list[Fund]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT symbol, ins_code, latin_symbol, name, resolved FROM funds ORDER BY catalog_order, symbol"
            ).fetchall()
        out: list[Fund] = []
        for r in rows:
            out.append(
                Fund(
                    ins_code=r["ins_code"] or "",
                    symbol=r["symbol"],
                    name=r["name"] or r["symbol"],
                    latin_symbol=r["latin_symbol"] or "",
                    resolved=bool(r["resolved"]) and bool(r["ins_code"]),
                )
            )
        return out

    def get_fund(self, symbol: str) -> Optional[Fund]:
        for f in self.list_funds():
            if f.symbol == symbol or f.ins_code == symbol:
                return f
        return None

    # -- candles --------------------------------------------------------- #
    def upsert_candles(self, ins_code: str, candles: Sequence[Candle]) -> int:
        if not candles:
            return 0
        rows = [
            (
                ins_code,
                c.date,
                c.open,
                c.high,
                c.low,
                c.close,
                c.last,
                c.yesterday,
                c.volume,
                c.value,
                c.trades,
            )
            for c in candles
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO candles (ins_code, date, open, high, low, close, last, yesterday, volume, value, trades)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ins_code, date) DO UPDATE SET
                    open = excluded.open, high = excluded.high, low = excluded.low, close = excluded.close,
                    last = excluded.last, yesterday = excluded.yesterday, volume = excluded.volume,
                    value = excluded.value, trades = excluded.trades
                """,
                rows,
            )
        return len(rows)

    def get_candles(
        self,
        ins_code: str,
        limit: Optional[int] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> list[Candle]:
        query = "SELECT * FROM candles WHERE ins_code = ?"
        params: list = [ins_code]
        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)
        if limit is not None and limit > 0:
            query += " ORDER BY date DESC LIMIT ?"
            params.append(int(limit))
            inner = query
            query = f"SELECT * FROM ({inner}) ORDER BY date ASC"
        else:
            query += " ORDER BY date ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            Candle(
                date=r["date"],
                open=r["open"],
                high=r["high"],
                low=r["low"],
                close=r["close"],
                last=r["last"],
                yesterday=r["yesterday"],
                volume=r["volume"],
                value=r["value"],
                trades=r["trades"],
            )
            for r in rows
        ]

    def candle_count(self, ins_code: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM candles WHERE ins_code = ?", (ins_code,)).fetchone()
        return int(row["n"]) if row else 0

    def latest_candles(self, ins_code: str, count: int = 2) -> list[Candle]:
        bars = self.get_candles(ins_code, limit=count)
        return bars

    # -- NAV ------------------------------------------------------------- #
    def save_nav(self, ins_code: str, day: str, nav: float, source: str = "") -> None:
        if nav is None or nav <= 0 or not day:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO nav (ins_code, date, nav, source, updated_at) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(ins_code, date) DO UPDATE SET
                    nav = excluded.nav, source = excluded.source, updated_at = excluded.updated_at
                """,
                (ins_code, day, float(nav), source, _now_iso()),
            )

    def latest_nav(self, ins_code: str) -> Optional[float]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT nav FROM nav WHERE ins_code = ? ORDER BY date DESC LIMIT 1", (ins_code,)
            ).fetchone()
        return float(row["nav"]) if row and row["nav"] else None

    # -- signals --------------------------------------------------------- #
    def save_signal(self, result: SignalResult) -> None:
        day = result.data_date or _now_iso()[:10]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO signals (ins_code, date, computed_at, action, score, confidence, price, market_open, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ins_code, date) DO UPDATE SET
                    computed_at = excluded.computed_at, action = excluded.action, score = excluded.score,
                    confidence = excluded.confidence, price = excluded.price, market_open = excluded.market_open,
                    payload_json = excluded.payload_json
                """,
                (
                    result.ins_code,
                    day,
                    result.as_of,
                    result.action,
                    result.score,
                    result.confidence,
                    result.price,
                    1 if result.market_open else 0,
                    json.dumps(result.to_dict(), ensure_ascii=False),
                ),
            )

    def get_signal(self, ins_code: str, day: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM signals WHERE ins_code = ? AND date = ?", (ins_code, day)
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["payload_json"])
        except ValueError:
            return None

    def get_last_signal(self, ins_code: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM signals WHERE ins_code = ? ORDER BY date DESC LIMIT 1", (ins_code,)
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["payload_json"])
        except ValueError:
            return None

    # -- scheduled signals (three fixed slots per day) ------------------- #
    def save_scheduled_signal(self, ins_code: str, day: str, slot: str, payload: dict) -> bool:
        """Store one scheduled signal. Returns False if (day, slot) already exists."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO scheduled_signals (ins_code, day, slot, due_at, computed_at, action, price, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ins_code, day, slot) DO NOTHING
                """,
                (
                    ins_code,
                    day,
                    slot,
                    str(payload.get("due_at", "")),
                    str(payload.get("computed_at", "")),
                    str(payload.get("action", "HOLD")),
                    float(payload.get("price") or 0.0),
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            return cursor.rowcount > 0

    def get_scheduled_signal(self, ins_code: str, day: str, slot: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM scheduled_signals WHERE ins_code = ? AND day = ? AND slot = ?",
                (ins_code, day, slot),
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["payload_json"])
        except ValueError:
            return None

    def list_scheduled_signals(self, ins_code: str, limit: Optional[int] = None) -> list[dict]:
        """Stored scheduled signals, newest first (day DESC, slot DESC)."""
        query = "SELECT payload_json FROM scheduled_signals WHERE ins_code = ? ORDER BY day DESC, slot DESC"
        params: list = [ins_code]
        if limit is not None and int(limit) > 0:
            query += " LIMIT ?"
            params.append(int(limit))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        out: list[dict] = []
        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
            except ValueError:
                continue
            if isinstance(payload, dict):
                out.append(payload)
        return out

    def count_scheduled_signals(self, ins_code: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM scheduled_signals WHERE ins_code = ?", (ins_code,)
            ).fetchone()
        return int(row["n"]) if row else 0

    # -- intraday -------------------------------------------------------- #
    def save_intraday(self, ins_code: str, bars: Sequence[dict]) -> int:
        rows = [
            (ins_code, b["date"], b["time"], float(b.get("price") or 0), float(b.get("volume") or 0))
            for b in bars
            if b.get("date") and b.get("time")
        ]
        if not rows:
            return 0
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO intraday (ins_code, date, time, price, volume) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(ins_code, date, time) DO UPDATE SET price = excluded.price, volume = excluded.volume
                """,
                rows,
            )
        return len(rows)

    def get_intraday(self, ins_code: str, day: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT date, time, price, volume FROM intraday WHERE ins_code = ? AND date = ? ORDER BY time ASC",
                (ins_code, day),
            ).fetchall()
        return [dict(r) for r in rows]

    # -- meta / stats ---------------------------------------------------- #
    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def get_meta(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def stats(self) -> dict:
        with self._connect() as conn:
            funds = conn.execute("SELECT COUNT(*) AS n FROM funds WHERE resolved = 1").fetchone()["n"]
            candles = conn.execute("SELECT COUNT(*) AS n FROM candles").fetchone()["n"]
            navs = conn.execute("SELECT COUNT(*) AS n FROM nav").fetchone()["n"]
            signals = conn.execute("SELECT COUNT(*) AS n FROM signals").fetchone()["n"]
            span = conn.execute("SELECT MIN(date) AS a, MAX(date) AS b FROM candles").fetchone()
        return {
            "funds": int(funds),
            "candles": int(candles),
            "nav_rows": int(navs),
            "signals": int(signals),
            "first_date": span["a"] or "",
            "last_date": span["b"] or "",
        }
