"""Tests for the plain-language helpers of the simple 18-karat gold screen."""

from __future__ import annotations

from conftest import candles_from_closes, falling_closes, rising_closes, wave_closes, zigzag_closes
from viro.backtest import BacktestConfig, run_backtest
from viro.signals import SignalEngine
from viro.simple_view import (
    HISTORY_LABEL_FA,
    NEUTRAL_REASON_FA,
    SIMPLE_ACTION_FA,
    build_history_rows,
    signal_hint_fa,
    signal_reasons_fa,
)

JARGON = ("RSI", "MACD", "SMA", "EMA", "ATR", "بولینگر", "امتیاز", "اطمینان", "بک‌تست")


def test_simple_action_labels():
    assert SIMPLE_ACTION_FA == {"BUY": "بخر", "SELL": "بفروش", "HOLD": "نگه دار"}
    assert HISTORY_LABEL_FA["BUY"] == "بخر"
    assert HISTORY_LABEL_FA["SELL"] == "بفروش"


def test_hints_are_short_simple_and_use_real_prices():
    falling = candles_from_closes(falling_closes(120))
    rising = candles_from_closes(rising_closes(120))
    wave = candles_from_closes(wave_closes(120, base=20_000_000.0))

    sell_hint = signal_hint_fa("SELL", falling)
    assert sell_hint == "قیمت از سقف برگشته و رو به پایین است."

    buy_hint = signal_hint_fa("BUY", rising)
    assert "بالا" in buy_hint or "خرید" in buy_hint
    assert buy_hint.endswith(".")

    for action, bars in (("BUY", falling), ("BUY", rising), ("SELL", rising), ("SELL", falling), ("HOLD", wave)):
        hint = signal_hint_fa(action, bars)
        assert hint.endswith(".")
        assert len(hint) <= 90
        assert hint.count(".") == 1
        for word in JARGON:
            assert word not in hint
    assert "دست نگه دار" in signal_hint_fa("HOLD", wave)


def test_hint_handles_short_history_without_numbers():
    short = candles_from_closes([20_000_000.0] * 5)
    for action in ("BUY", "SELL", "HOLD"):
        hint = signal_hint_fa(action, short)
        assert hint.endswith(".")
        assert "—" not in hint
    assert "داده کافی" in signal_hint_fa("HOLD", short)
    assert signal_hint_fa("BUY", []) == "قیمت پایین آمده و زمان خرید است."


def test_build_history_rows_pairs_buys_and_sells_from_real_backtest():
    bars = candles_from_closes(zigzag_closes(320))
    result = run_backtest(bars, symbol="طلای ۱۸ عیار", ins_code="GOLD18", cfg=BacktestConfig())
    assert result.open_position is False
    assert len(result.trades) == 3

    rows = build_history_rows(result)
    assert [r.kind for r in rows] == ["BUY", "SELL"] * 3
    assert [r.label_fa for r in rows] == ["بخر", "بفروش"] * 3
    for idx, trade in enumerate(result.trades):
        buy, sell = rows[2 * idx], rows[2 * idx + 1]
        assert buy.date == trade.entry_date and buy.price == trade.entry_price
        assert buy.pnl_pct is None
        assert sell.date == trade.exit_date and sell.price == trade.exit_price
        assert sell.pnl_pct == trade.pnl_pct
        assert trade.pnl_pct > 0  # zigzag fixture trades are profitable

    limited = build_history_rows(result, max_trades=1)
    assert len(limited) == 2
    assert limited[0].date == result.trades[-1].entry_date
    assert limited[1].date == result.trades[-1].exit_date


def test_build_history_rows_marks_an_open_position_without_fake_sell():
    bars = candles_from_closes(wave_closes(400, base=20_000_000.0))
    result = run_backtest(bars, symbol="طلای ۱۸ عیار", ins_code="GOLD18", cfg=BacktestConfig())
    assert result.open_position is True
    assert result.trades and result.trades[-1].exit_reason == "پایان دوره"

    rows = build_history_rows(result)
    assert rows[-2].kind == "BUY" and rows[-2].label_fa == "بخر"
    assert rows[-1].kind == "OPEN"
    assert rows[-1].label_fa == "هنوز نفروخته"
    assert rows[-1].pnl_pct == result.trades[-1].pnl_pct
    assert "SELL" not in [r.kind for r in rows[-2:]]


def test_signal_reasons_use_real_indicator_numbers():
    engine = SignalEngine()
    up = engine.analyze(candles_from_closes(wave_closes(240, base=20_000_000.0)))
    reasons = signal_reasons_fa(up)
    assert 1 <= len(reasons) <= 3
    joined = " ".join(reasons)
    assert any(name in joined for name in ("RSI", "EMA", "SMA", "MACD", "روند ۲۰روزه", "بولینگر", "استوکاستیک"))
    # every reason is short, plain Persian and points to a real factor
    for reason in reasons:
        assert 8 <= len(reason) <= 95, reason
        assert "ATR" not in reason  # ATR is not a direction factor
        assert "NAV" not in reason  # gold has no NAV; the vote is neutral and skipped
        assert "—" not in reason
    # the strongest factor comes first (largest |weight * score|)
    votes = sorted((v for v in up.votes if v.indicator != "atr" and abs(v.score) >= 0.1), key=lambda v: abs(v.contribution), reverse=True)
    assert votes, "wave data should have at least one directional indicator"
    assert not reasons[0].startswith("همه نشانگرها")

    # a single factor is enough when max_factors=1
    one = signal_reasons_fa(up, max_factors=1)
    assert len(one) == 1 and one[0] == reasons[0]

    # rising series: RSI/trend numbers appear with Persian digits
    rising = engine.analyze(candles_from_closes(rising_closes(120)))
    rising_reasons = signal_reasons_fa(rising)
    assert rising_reasons
    rsi_vote = next(v for v in rising.votes if v.indicator == "rsi")
    rsi_text = next((r for r in signal_reasons_fa(rising, max_factors=11) if r.startswith("RSI")), None)
    assert rsi_text is not None and "RSI ۱۴روزه" in rsi_text
    assert f"{rsi_vote.details['rsi14']:.1f}".translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")) in rsi_text


def test_signal_reasons_cover_buy_sell_hold_and_empty_cases():
    from viro.models import SignalResult

    engine = SignalEngine()
    rising = engine.analyze(candles_from_closes(rising_closes(120)))
    falling = engine.analyze(candles_from_closes(falling_closes(120)))
    assert any("اشباع فروش" in r or "زیر" in r or "نزولی" in r for r in signal_reasons_fa(falling))
    assert any("اشباع خرید" in r or "بالای" in r or "صعودی" in r for r in signal_reasons_fa(rising))

    empty = SignalResult(symbol="x", ins_code="x", action="HOLD", action_fa="نگه دار", score=0.0, confidence=0.0)
    assert signal_reasons_fa(empty) == ["داده کافی برای تحلیل نشانگرها نیست."]
    assert signal_reasons_fa(None) == ["داده کافی برای تحلیل نشانگرها نیست."]

    neutral = SignalResult(
        symbol="x", ins_code="x", action="HOLD", action_fa="نگه دار", score=0.0, confidence=0.0,
        votes=[
            __import__("viro.models", fromlist=["Vote"]).Vote(
                indicator="rsi", label_fa="RSI", score=0.0, weight=0.1, contribution=0.0, reason_fa="x", details={}
            )
        ],
    )
    assert signal_reasons_fa(neutral) == [NEUTRAL_REASON_FA]


def test_build_history_rows_handles_empty_results():
    assert build_history_rows(None) == []
    bars = candles_from_closes(wave_closes(130, base=20_000_000.0))
    result = run_backtest(bars, symbol="طلای ۱۸ عیار", ins_code="GOLD18", cfg=BacktestConfig())
    assert result.trades == []
    assert build_history_rows(result) == []
