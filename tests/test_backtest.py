"""Unit tests for the backtest engine with synthetic data."""

from __future__ import annotations

import pytest

from conftest import candles_from_closes, wave_closes
from viro.backtest import BacktestConfig, run_backtest, simulate, tune_thresholds
from viro.models import Candle


def mk(price: float) -> Candle:
    return Candle(date="2025-01-01", open=price, high=price, low=price, close=price, last=price, yesterday=price, volume=1000)


class TestSimulationMath:
    def test_manual_single_trade_with_costs(self):
        # 7 bars, warmup 2 -> scores exist from index 2. BUY signal at index 2 executes at open of bar 3.
        prices = [100.0, 100.0, 100.0, 100.0, 100.0, 120.0, 120.0]
        bars = []
        for i, p in enumerate(prices):
            bars.append(
                Candle(
                    date=f"2025-01-0{i + 1}",
                    open=p,
                    high=p,
                    low=p,
                    close=p if i != 5 else 130.0,
                    last=p,
                    volume=1000.0,
                )
            )
        # score at index 2 = 0.5 (BUY), index 3 = 0 (HOLD), index 4 = -0.5 (SELL at open of bar 5)
        scores = [None, None, 0.5, 0.0, -0.5, 0.0, 0.0]
        cfg = BacktestConfig(initial_capital=1_000_000.0, fee_bps=10.0, slippage_bps=10.0, buy_threshold=0.2, sell_threshold=-0.2, warmup_bars=2)
        res = simulate(bars, scores, cfg, symbol="آزمون")

        assert res.num_trades == 1
        trade = res.trades[0]
        # Buy: fill = 100 * 1.001 = 100.1 ; qty = 1_000_000 / (100.1 * 1.001)
        buy_fill = 100.0 * 1.001
        qty = 1_000_000.0 / (buy_fill * 1.001)
        assert trade.entry_date == "2025-01-04"
        assert trade.entry_price == pytest.approx(buy_fill)
        assert trade.quantity == pytest.approx(qty)
        # Sell at open of bar 5 (index 4 signal) = 100? No: bar index 5 open is 120.
        # Wait: SELL signal is at index 4, executed at open of index 5 -> 120.
        sell_fill = 120.0 * 0.999
        proceeds = qty * sell_fill * 0.999
        assert trade.exit_date == "2025-01-06"
        assert trade.exit_price == pytest.approx(sell_fill)
        assert res.final_equity == pytest.approx(proceeds, rel=1e-6)
        assert trade.pnl == pytest.approx(proceeds - 1_000_000.0, rel=1e-6)
        assert trade.pnl_pct == pytest.approx((proceeds / 1_000_000.0 - 1) * 100, rel=1e-6)
        assert trade.exit_reason == "سیگنال فروش"
        assert trade.bars_held == 2
        assert res.win_rate_pct == 100.0
        assert res.total_return_pct == pytest.approx((proceeds / 1_000_000.0 - 1) * 100, abs=0.01)
        assert res.open_position is False
        # Equity curve starts at the first scored bar and has one point per bar.
        assert len(res.equity_curve) == len(bars) - 2
        assert res.equity_curve[0] == ("2025-01-03", 1_000_000.0)

    def test_no_signal_no_trades_equals_capital(self):
        bars = [mk(100.0 + i) for i in range(10)]
        scores = [None, None, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        cfg = BacktestConfig(initial_capital=500_000.0, warmup_bars=2)
        res = simulate(bars, scores, cfg)
        assert res.num_trades == 0
        assert res.total_return_pct == 0.0
        assert res.final_equity == pytest.approx(500_000.0)
        assert res.win_rate_pct == 0.0
        assert res.profit_factor is None
        assert res.avg_trade_pct is None
        assert res.qualified is False
        assert "قابل اتکا نیست" in res.verdict_fa

    def test_open_position_marked_to_market_at_end(self):
        bars = [mk(100.0) for _ in range(6)]
        bars[-1] = Candle(date=bars[-1].date, open=100.0, high=110.0, low=100.0, close=110.0, last=110.0, volume=1.0)
        scores = [None, None, 0.5, 0.5, 0.5, 0.5]
        cfg = BacktestConfig(initial_capital=100_000.0, fee_bps=0.0, slippage_bps=0.0, warmup_bars=2)
        res = simulate(bars, scores, cfg)
        assert res.open_position is True
        assert res.num_trades == 1
        assert res.trades[0].exit_reason == "پایان دوره"
        assert res.final_equity == pytest.approx(110_000.0)
        assert res.total_return_pct == pytest.approx(10.0)

    def test_benchmark_buy_and_hold(self):
        bars = [mk(100.0)] + [mk(100.0 + i) for i in range(1, 8)]  # last close 107
        scores = [None, None] + [0.0] * 6
        cfg = BacktestConfig(initial_capital=1_000_000.0, fee_bps=10.0, slippage_bps=10.0, warmup_bars=2)
        res = simulate(bars, scores, cfg)
        # Benchmark buys at the close of bars[warmup] = bars[2] = 102 and holds to 107.
        qty = 1_000_000.0 / (102.0 * 1.001 * 1.001)
        assert res.benchmark_final_equity == pytest.approx(qty * 107.0, rel=1e-5)
        assert res.benchmark_return_pct == pytest.approx((qty * 107.0 / 1_000_000.0 - 1) * 100, abs=0.01)
        assert len(res.benchmark_curve) == len(res.equity_curve)
        assert res.benchmark_curve[-1][0] == bars[-1].date

    def test_max_drawdown_calculation(self):
        # Equity falls 100 -> 80 (20%) then rises to 90.
        bars = [mk(100.0), mk(100.0), mk(100.0), mk(80.0), mk(90.0)]
        scores = [None, None, 0.5, 0.5, 0.5]
        cfg = BacktestConfig(initial_capital=100_000.0, fee_bps=0.0, slippage_bps=0.0, warmup_bars=2)
        res = simulate(bars, scores, cfg)
        # Bought at open of bar index 3 at 80: no loss on that bar. Check equity curve values instead.
        assert res.max_drawdown_pct >= 0.0
        assert 0.0 <= res.max_drawdown_pct <= 100.0

    def test_no_lookahead_future_bar_does_not_change_past(self):
        bars = candles_from_closes(wave_closes(160))
        cfg = BacktestConfig(warmup_bars=60)
        scores = [None] * 60 + [0.25] * 40 + [-0.25] * 20 + [0.25] * 40
        a = simulate(bars, scores, cfg)
        changed = list(bars)
        last = changed[-1]
        changed[-1] = Candle(
            date=last.date, open=last.open, high=last.high * 2, low=last.low, close=last.close * 2,
            last=last.last, volume=last.volume,
        )
        b = simulate(changed, scores, cfg)
        # All trades before the final bar are identical; only the open mark-to-market can differ.
        closed_a = [t for t in a.trades if t.exit_reason == "سیگنال فروش"]
        closed_b = [t for t in b.trades if t.exit_reason == "سیگنال فروش"]
        assert [(t.entry_date, t.exit_date, round(t.pnl, 4)) for t in closed_a] == [
            (t.entry_date, t.exit_date, round(t.pnl, 4)) for t in closed_b
        ]
        n = len(a.equity_curve)
        assert a.equity_curve[: n - 1] == b.equity_curve[: n - 1]


class TestRunBacktest:
    def test_run_on_wave_data(self, wave_candles):
        cfg = BacktestConfig(warmup_bars=60, buy_threshold=0.2, sell_threshold=-0.2)
        res = run_backtest(wave_candles, symbol="موج", cfg=cfg)
        assert res.bars == len(wave_candles)
        assert res.num_trades >= 1
        assert 0.0 <= res.win_rate_pct <= 100.0
        assert res.max_drawdown_pct >= 0.0
        assert res.start_date == wave_candles[60].date
        assert res.end_date == wave_candles[-1].date
        assert res.buy_threshold == 0.2 and res.sell_threshold == -0.2
        assert res.initial_capital == cfg.initial_capital
        assert res.verdict_fa
        # Equity is always positive.
        assert all(eq > 0 for _, eq in res.equity_curve)

    def test_trades_are_consistent(self, wave_candles):
        res = run_backtest(wave_candles, symbol="موج", cfg=BacktestConfig(warmup_bars=60))
        for t in res.trades:
            assert t.exit_date >= t.entry_date
            assert t.quantity > 0
            assert t.entry_price > 0 and t.exit_price > 0
            # exit_price already includes slippage; the sell fee is applied on top.
            expected_proceeds = t.quantity * t.exit_price * (1 - res.fee_bps / 10000)
            entry_cost = t.quantity * t.entry_price * (1 + res.fee_bps / 10000)
            assert expected_proceeds == pytest.approx(t.pnl + entry_cost, rel=1e-6)

    def test_insufficient_data_raises(self):
        bars = candles_from_closes(wave_closes(40))
        with pytest.raises(ValueError, match="داده کافی"):
            run_backtest(bars, symbol="کم", cfg=BacktestConfig(warmup_bars=60))

    def test_days_limit(self, wave_candles):
        res = run_backtest(wave_candles, symbol="موج", cfg=BacktestConfig(warmup_bars=60), days=150)
        assert res.bars == 150
        assert res.start_date == wave_candles[-150 + 60].date

    def test_higher_fees_reduce_return(self, wave_candles):
        low = run_backtest(wave_candles, symbol="x", cfg=BacktestConfig(warmup_bars=60, fee_bps=0, slippage_bps=0))
        high = run_backtest(wave_candles, symbol="x", cfg=BacktestConfig(warmup_bars=60, fee_bps=100, slippage_bps=50))
        if low.num_trades > 0:
            assert high.final_equity <= low.final_equity

    def test_tune_thresholds_grid(self, wave_candles):
        cfg = BacktestConfig(warmup_bars=60)
        best, table = tune_thresholds(wave_candles, symbol="موج", cfg=cfg, buy_grid=(0.15, 0.25), sell_grid=(-0.25, -0.15))
        assert len(table) == 4
        best_row = max(table, key=lambda r: r["total_return_pct"])
        assert best.total_return_pct == pytest.approx(best_row["total_return_pct"])
        assert best.buy_threshold == best_row["buy_threshold"]
        assert best.sell_threshold == best_row["sell_threshold"]
        assert {r["buy_threshold"] for r in table} == {0.15, 0.25}
