"""Backtest engine on real historical candles.

Rules (written down so results are not exaggerated):
* Signals are computed on the close of day t and executed at the open of day t+1.
  This avoids look-ahead bias.
* Long-only. Gold ETFs are bought and later sold; no short selling, no leverage.
* Every buy and sell pays the configured fee and slippage (both sides).
* Commission and slippage are realistic assumptions, not exact broker tariffs.
* NAV history is not available from TSETMC, so the NAV-bubble indicator is
  neutral (score 0) inside the backtest. Signals therefore use 10 of 11 indicators.
* Past performance does not guarantee future results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from .config import DEFAULT_BUY_THRESHOLD, DEFAULT_SELL_THRESHOLD, DEFAULT_WEIGHTS
from .models import Candle
from .signals import SignalEngine

# Indicators only look at the recent history. Slicing the data to this window
# keeps backtests fast and does not change results materially.
SCORE_WINDOW = 180


@dataclass
class BacktestConfig:
    initial_capital: float = 1_000_000_000.0  # rials
    fee_bps: float = 15.0  # per side (0.15%)
    slippage_bps: float = 5.0  # per side (0.05%)
    buy_threshold: float = DEFAULT_BUY_THRESHOLD
    sell_threshold: float = DEFAULT_SELL_THRESHOLD
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    warmup_bars: int = 60


@dataclass
class Trade:
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    quantity: float
    pnl: float
    pnl_pct: float
    bars_held: int
    exit_reason: str  # "سیگنال فروش" | "پایان دوره"


@dataclass
class BacktestResult:
    symbol: str
    ins_code: str
    start_date: str
    end_date: str
    bars: int
    trades: list[Trade]
    num_trades: int
    win_rate_pct: float
    total_return_pct: float
    final_equity: float
    initial_capital: float
    max_drawdown_pct: float
    benchmark_return_pct: float
    benchmark_final_equity: float
    benchmark_max_drawdown_pct: float
    avg_trade_pct: Optional[float]
    profit_factor: Optional[float]
    exposure_pct: float
    open_position: bool
    buy_threshold: float
    sell_threshold: float
    fee_bps: float
    slippage_bps: float
    equity_curve: list[tuple[str, float]]
    benchmark_curve: list[tuple[str, float]]
    qualified: bool  # enough trades to say anything meaningful
    verdict_fa: str = ""


def _load_candles(candles: Sequence[Candle], days: Optional[int]) -> list[Candle]:
    bars = sorted((c for c in candles if c is not None), key=lambda c: c.date)
    if days is not None and days > 0:
        bars = bars[-days:]
    return bars


def compute_score_series(
    candles: Sequence[Candle],
    symbol: str = "",
    cfg: Optional[BacktestConfig] = None,
    market_note_fa: str = "",
) -> list[Optional[float]]:
    """Weighted score for each bar (None before warm-up). Threshold-independent."""
    cfg = cfg or BacktestConfig()
    engine = SignalEngine(
        weights=cfg.weights,
        buy_threshold=cfg.buy_threshold,
        sell_threshold=cfg.sell_threshold,
    )
    n = len(candles)
    warmup = max(0, min(cfg.warmup_bars, n - 1))
    scores: list[Optional[float]] = [None] * n
    for i in range(warmup, n):
        window = candles[max(0, i + 1 - SCORE_WINDOW) : i + 1]
        result = engine.analyze(
            window,
            symbol=symbol,
            ins_code="",
            nav=None,
            market_open=True,
            market_note_fa=market_note_fa,
        )
        scores[i] = result.score
    return scores


def _action_for(score: Optional[float], buy_threshold: float, sell_threshold: float) -> str:
    if score is None:
        return "HOLD"
    if score >= buy_threshold:
        return "BUY"
    if score <= sell_threshold:
        return "SELL"
    return "HOLD"


def simulate(
    candles: Sequence[Candle],
    scores: Sequence[Optional[float]],
    cfg: BacktestConfig,
    symbol: str = "",
    ins_code: str = "",
) -> BacktestResult:
    """Run the long-only simulation over precomputed scores."""
    bars = list(candles)
    n = len(bars)
    if n < 3:
        raise ValueError("برای بک‌تست حداقل ۳ کندل لازم است.")
    warmup = max(0, min(cfg.warmup_bars, n - 2))
    start = warmup  # first index with a score and an equity point

    fee = max(0.0, cfg.fee_bps) / 10_000.0
    slip = max(0.0, cfg.slippage_bps) / 10_000.0

    cash = float(cfg.initial_capital)
    qty = 0.0
    entry_price = 0.0
    entry_date = ""
    entry_index = 0
    entry_cost = 0.0
    in_position = False

    trades: list[Trade] = []
    equity_curve: list[tuple[str, float]] = [(bars[start].date, cash)]
    days_in_position = 0

    for i in range(start + 1, n):
        action = _action_for(scores[i - 1], cfg.buy_threshold, cfg.sell_threshold)
        bar = bars[i]

        if action == "BUY" and not in_position:
            raw_price = bar.open if bar.open > 0 else bar.close
            if raw_price > 0:
                fill = raw_price * (1.0 + slip)
                qty = cash / (fill * (1.0 + fee))
                entry_cost = cash
                cash = 0.0
                entry_price = fill
                entry_date = bar.date
                entry_index = i
                in_position = True
        elif action == "SELL" and in_position:
            raw_price = bar.open if bar.open > 0 else bar.close
            if raw_price > 0:
                fill = raw_price * (1.0 - slip)
                proceeds = qty * fill * (1.0 - fee)
                cash = proceeds
                pnl = proceeds - entry_cost
                trades.append(
                    Trade(
                        entry_date=entry_date,
                        entry_price=entry_price,
                        exit_date=bar.date,
                        exit_price=fill,
                        quantity=qty,
                        pnl=pnl,
                        pnl_pct=(pnl / entry_cost * 100.0) if entry_cost > 0 else 0.0,
                        bars_held=i - entry_index,
                        exit_reason="سیگنال فروش",
                    )
                )
                qty = 0.0
                in_position = False

        if in_position:
            days_in_position += 1
        equity_curve.append((bar.date, cash + qty * bar.close))

    # Mark-to-market close of an open position at the end of the period.
    open_position = in_position
    if in_position:
        last = bars[-1]
        fill = last.close * (1.0 - slip)
        proceeds = qty * fill * (1.0 - fee)
        pnl = proceeds - entry_cost
        trades.append(
            Trade(
                entry_date=entry_date,
                entry_price=entry_price,
                exit_date=last.date,
                exit_price=fill,
                quantity=qty,
                pnl=pnl,
                pnl_pct=(pnl / entry_cost * 100.0) if entry_cost > 0 else 0.0,
                bars_held=(n - 1) - entry_index,
                exit_reason="پایان دوره",
            )
        )
        equity_curve[-1] = (last.date, proceeds)

    # ---- metrics ------------------------------------------------------- #
    final_equity = equity_curve[-1][1]
    initial = float(cfg.initial_capital)
    total_return_pct = (final_equity / initial - 1.0) * 100.0 if initial > 0 else 0.0
    max_dd = _max_drawdown_pct([eq for _, eq in equity_curve], initial)

    # Benchmark: buy at the close of the first bar (same moment the strategy starts).
    first = bars[start]
    bench_cash = 0.0
    bench_qty = 0.0
    if first.close > 0:
        fill = first.close * (1.0 + slip)
        bench_qty = initial / (fill * (1.0 + fee))
    else:
        bench_cash = initial
    benchmark_curve: list[tuple[str, float]] = [(first.date, bench_cash + bench_qty * first.close)]
    for bar in bars[start + 1 :]:
        benchmark_curve.append((bar.date, bench_cash + bench_qty * bar.close))
    benchmark_final = benchmark_curve[-1][1]
    benchmark_return_pct = (benchmark_final / initial - 1.0) * 100.0 if initial > 0 else 0.0
    benchmark_max_dd = _max_drawdown_pct([eq for _, eq in benchmark_curve], initial)

    num_trades = len(trades)
    wins = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl <= 0]
    win_rate_pct = (len(wins) / num_trades * 100.0) if num_trades else 0.0
    gross_profit = sum(t.pnl for t in wins)
    gross_loss = -sum(t.pnl for t in losses)
    profit_factor: Optional[float] = None
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    avg_trade_pct = (sum(t.pnl_pct for t in trades) / num_trades) if num_trades else None
    total_days = max(1, n - 1 - start)
    exposure_pct = days_in_position / total_days * 100.0

    result = BacktestResult(
        symbol=symbol,
        ins_code=ins_code,
        start_date=bars[start].date,
        end_date=bars[-1].date,
        bars=n,
        trades=trades,
        num_trades=num_trades,
        win_rate_pct=round(win_rate_pct, 2),
        total_return_pct=round(total_return_pct, 2),
        final_equity=round(final_equity, 0),
        initial_capital=initial,
        max_drawdown_pct=round(max_dd, 2),
        benchmark_return_pct=round(benchmark_return_pct, 2),
        benchmark_final_equity=round(benchmark_final, 0),
        benchmark_max_drawdown_pct=round(benchmark_max_dd, 2),
        avg_trade_pct=round(avg_trade_pct, 2) if avg_trade_pct is not None else None,
        profit_factor=round(profit_factor, 2) if profit_factor is not None else None,
        exposure_pct=round(exposure_pct, 1),
        open_position=open_position,
        buy_threshold=cfg.buy_threshold,
        sell_threshold=cfg.sell_threshold,
        fee_bps=cfg.fee_bps,
        slippage_bps=cfg.slippage_bps,
        equity_curve=equity_curve,
        benchmark_curve=benchmark_curve,
        qualified=num_trades >= 8,
    )
    result.verdict_fa = _verdict_fa(result)
    return result


def _max_drawdown_pct(equity: Sequence[float], initial: float) -> float:
    peak = max(initial, equity[0] if equity else initial)
    max_dd = 0.0
    for value in equity:
        if value > peak:
            peak = value
        if peak > 0:
            dd = (peak - value) / peak * 100.0
            if dd > max_dd:
                max_dd = dd
    return max_dd


def _verdict_fa(r: BacktestResult) -> str:
    """Honest summary sentence for the result."""
    diff = r.total_return_pct - r.benchmark_return_pct
    if not r.qualified:
        return (
            f"تعداد معامله‌ها کم است ({r.num_trades} معامله)؛ نتیجه از نظر آماری قابل اتکا نیست "
            "و نباید مبنای تصمیم‌گیری قرار گیرد."
        )
    if diff > 1.0:
        relation = f"بهتر از نگه داشتن صندوق به میزان {diff:.1f} واحد درصد"
    elif diff < -1.0:
        relation = f"بدتر از نگه داشتن صندوق به میزان {abs(diff):.1f} واحد درصد"
    else:
        relation = "تقریباً برابر با نگه داشتن صندوق"
    risk = (
        "با افت سرمایه بیشتر از روش نگه داشتن"
        if r.max_drawdown_pct > r.benchmark_max_drawdown_pct + 0.5
        else "با افت سرمایه مشابه یا کمتر از روش نگه داشتن"
    )
    return (
        f"در این بازه، استراتژی {relation} عمل کرده و {risk} است. "
        "این نتیجه فقط برای داده گذشته است و تضمینی برای آینده نیست."
    )


def run_backtest(
    candles: Sequence[Candle],
    symbol: str = "",
    ins_code: str = "",
    cfg: Optional[BacktestConfig] = None,
    days: Optional[int] = None,
) -> BacktestResult:
    """Compute scores and simulate the strategy on real candles."""
    cfg = cfg or BacktestConfig()
    bars = _load_candles(candles, days)
    if len(bars) <= cfg.warmup_bars + 5:
        raise ValueError(
            f"داده کافی برای بک‌تست نیست: {len(bars)} کندل موجود است و حداقل "
            f"{cfg.warmup_bars + 6} کندل لازم است."
        )
    scores = compute_score_series(bars, symbol=symbol, cfg=cfg)
    return simulate(bars, scores, cfg, symbol=symbol, ins_code=ins_code)


def tune_thresholds(
    candles: Sequence[Candle],
    symbol: str = "",
    ins_code: str = "",
    cfg: Optional[BacktestConfig] = None,
    days: Optional[int] = None,
    buy_grid: Sequence[float] = (0.15, 0.20, 0.25, 0.30, 0.35),
    sell_grid: Sequence[float] = (-0.15, -0.20, -0.25, -0.30, -0.35),
) -> tuple[BacktestResult, list[dict]]:
    """Grid-search buy/sell thresholds on the same data.

    Returns (best_result, table). The table lists every tested pair. The best
    pair is selected by total return; this is an in-sample fit and can overfit.
    """
    cfg = cfg or BacktestConfig()
    bars = _load_candles(candles, days)
    if len(bars) <= cfg.warmup_bars + 5:
        raise ValueError(
            f"داده کافی برای بک‌تست نیست: {len(bars)} کندل موجود است و حداقل "
            f"{cfg.warmup_bars + 6} کندل لازم است."
        )
    scores = compute_score_series(bars, symbol=symbol, cfg=cfg)
    table: list[dict] = []
    best: Optional[BacktestResult] = None
    for bt in buy_grid:
        for st in sell_grid:
            if st >= 0:
                continue
            trial_cfg = BacktestConfig(**{**cfg.__dict__, "buy_threshold": float(bt), "sell_threshold": float(st)})
            res = simulate(bars, scores, trial_cfg, symbol=symbol, ins_code=ins_code)
            table.append(
                {
                    "buy_threshold": float(bt),
                    "sell_threshold": float(st),
                    "total_return_pct": res.total_return_pct,
                    "num_trades": res.num_trades,
                    "win_rate_pct": res.win_rate_pct,
                    "max_drawdown_pct": res.max_drawdown_pct,
                }
            )
            if best is None or res.total_return_pct > best.total_return_pct:
                best = res
    assert best is not None
    return best, table
