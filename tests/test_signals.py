"""Unit tests for the signal engine with synthetic candles."""

from __future__ import annotations

import math
from datetime import datetime

import pytest

from conftest import candles_from_closes, falling_closes, rising_closes, wave_closes
from viro.config import INDICATOR_KEYS
from viro.signals import SignalEngine


def engine_with(**kwargs) -> SignalEngine:
    base = {"buy_threshold": 0.05, "sell_threshold": -0.05}
    base.update(kwargs)
    return SignalEngine(**base)


class TestStructure:
    def test_one_vote_and_reason_per_indicator(self, rising_candles):
        result = engine_with().analyze(rising_candles, symbol="آزمون", ins_code="1", nav=9000.0)
        assert len(result.votes) == len(INDICATOR_KEYS) == 11
        assert len(result.reasons) == 11
        assert {v.indicator for v in result.votes} == set(INDICATOR_KEYS)
        for reason in result.reasons:
            assert reason.text_fa.strip()
            assert reason.label_fa.strip()
        # Reasons are sorted by absolute contribution (most influential first).
        contribs = [abs(r.contribution) for r in result.reasons]
        assert contribs == sorted(contribs, reverse=True)
        # Weighted score equals the sum of contributions.
        total = sum(v.contribution for v in result.votes)
        assert result.score == pytest.approx(max(-1.0, min(1.0, total)), abs=1e-3)
        # Weights are normalized.
        assert sum(v.weight for v in result.votes) == pytest.approx(1.0)
        assert all(-1.0 <= v.score <= 1.0 for v in result.votes)

    def test_no_data_returns_hold_with_zero_confidence(self):
        result = engine_with().analyze([], symbol="خالی")
        assert result.action == "HOLD"
        assert result.action_fa == "نگه دار"
        assert result.confidence == 0.0
        assert result.reasons == []
        assert "داده‌ای" in result.summary_fa

    def test_short_history_is_neutral_and_warns(self):
        candles = candles_from_closes([10000, 10100, 10050, 10200, 10150])
        result = engine_with().analyze(candles, symbol="کوتاه")
        assert result.action == "HOLD"
        assert result.score == 0.0
        assert "توجه" in result.summary_fa
        assert len(result.reasons) == 11  # still explains every indicator

    def test_confidence_bounds_and_summary(self, rising_candles):
        result = engine_with().analyze(rising_candles, symbol="آزمون")
        assert 5.0 <= result.confidence <= 95.0
        assert result.action_fa in {"خرید", "فروش", "نگه دار"}
        assert result.buy_votes + result.sell_votes + result.neutral_votes == 11
        assert "٪" in result.summary_fa

    def test_market_closed_note_is_kept(self, rising_candles):
        result = engine_with().analyze(
            rising_candles, symbol="آزمون", market_open=False, market_note_fa="بازار بسته است"
        )
        assert result.market_open is False
        assert result.market_note_fa == "بازار بسته است"
        assert result.as_of  # ISO timestamp present
        assert result.data_date == rising_candles[-1].date


class TestDirection:
    def test_rising_market_has_positive_score(self, rising_candles):
        result = engine_with().analyze(rising_candles, symbol="صعودی", nav=rising_candles[-1].close * 1.05)
        assert result.score > 0
        assert result.action == "BUY"
        assert result.action_fa == "خرید"

    def test_rising_and_falling_scores_differ_with_default_weights(self, rising_candles, falling_candles):
        up = engine_with().analyze(rising_candles, symbol="صعودی", nav=rising_candles[-1].close * 1.05)
        down = engine_with().analyze(falling_candles, symbol="نزولی", nav=falling_candles[-1].close * 1.2)
        assert up.score > down.score

    def test_trend_following_weights_sell_in_falling_market(self, falling_candles):
        trend_weights = {k: (1.0 if k in ("sma", "ema", "macd", "trend") else 0.0) for k in INDICATOR_KEYS}
        result = engine_with(weights=trend_weights).analyze(
            falling_candles, symbol="نزولی", nav=falling_candles[-1].close * 1.2
        )
        assert result.score < 0
        assert result.action == "SELL"
        assert result.action_fa == "فروش"

    def test_oversold_market_alone_gives_buy(self, falling_candles):
        # A sharp fall pushes oscillators into oversold territory -> contrarian BUY.
        oversold_weights = {k: (1.0 if k in ("rsi", "bollinger", "stochastic") else 0.0) for k in INDICATOR_KEYS}
        result = engine_with(weights=oversold_weights).analyze(falling_candles, symbol="نزولی")
        assert result.score > 0.3
        assert result.action == "BUY"
        assert any("اشباع فروش" in r.text_fa for r in result.reasons)

    def test_high_thresholds_give_hold(self, rising_candles):
        result = SignalEngine(buy_threshold=0.95, sell_threshold=-0.95).analyze(rising_candles, symbol="آزمون")
        assert result.action == "HOLD"
        assert result.action_fa == "نگه دار"

    def test_nav_premium_pulls_score_down(self, rising_candles):
        price = rising_candles[-1].close
        cheap = engine_with(weights={"nav": 1.0}).analyze(rising_candles, symbol="x", nav=price * 1.2)
        expensive = engine_with(weights={"nav": 1.0}).analyze(rising_candles, symbol="x", nav=price * 0.6)
        assert cheap.score == pytest.approx(0.8, abs=1e-6)
        assert cheap.action == "BUY"
        assert expensive.score == pytest.approx(-1.0, abs=1e-6)
        assert expensive.action == "SELL"
        assert any("حباب" in r.text_fa for r in expensive.reasons)

    def test_missing_nav_is_neutral_with_reason(self, rising_candles):
        result = engine_with(weights={"nav": 1.0}).analyze(rising_candles, symbol="x", nav=None)
        nav_vote = next(v for v in result.votes if v.indicator == "nav")
        assert nav_vote.score == 0.0
        assert "NAV" in nav_vote.reason_fa
        assert result.action == "HOLD"

    def test_weights_change_the_result(self, rising_candles):
        a = engine_with(weights={k: (1.0 if k == "nav" else 0.0) for k in INDICATOR_KEYS}).analyze(
            rising_candles, symbol="x", nav=rising_candles[-1].close * 1.5
        )
        b = engine_with(weights={k: (1.0 if k == "sma" else 0.0) for k in INDICATOR_KEYS}).analyze(
            rising_candles, symbol="x", nav=rising_candles[-1].close * 1.5
        )
        assert a.score == pytest.approx(0.8, abs=1e-6)
        assert b.score > 0
        assert a.action != "HOLD" and b.action != "HOLD"

    def test_extreme_scores_are_clamped(self, rising_candles):
        result = engine_with().analyze(rising_candles, symbol="x", nav=rising_candles[-1].close * 0.01)
        assert -1.0 <= result.score <= 1.0
        assert -1.0 <= result.confidence <= 100.0

    def test_reasons_are_persian_and_mention_values(self, wave_candles):
        result = engine_with().analyze(wave_candles, symbol="موج", nav=wave_candles[-1].close * 1.02)
        joined = " ".join(r.text_fa for r in result.reasons)
        for needle in ("RSI", "MACD", "بولینگر", "استوکاستیک", "ATR", "NAV", "SMA۲۰", "EMA۱۲"):
            assert needle in joined

    def test_stop_loss_and_target_from_atr(self, wave_candles):
        result = engine_with().analyze(wave_candles, symbol="موج")
        assert result.atr and result.atr > 0
        assert result.stop_loss == pytest.approx(result.price - 2 * result.atr, rel=1e-6)
        assert result.take_profit == pytest.approx(result.price + 3 * result.atr, rel=1e-6)
        assert result.stop_loss < result.price < result.take_profit

    def test_weird_data_never_raises(self):
        candles = candles_from_closes([0.0, 0.0, 1.0, 0.0, 2.0] * 10)
        result = engine_with().analyze(candles, symbol="خراب", nav=float("nan"))
        assert result.action in {"BUY", "SELL", "HOLD"}
        assert math.isfinite(result.score)
        assert math.isfinite(result.confidence)

    def test_deterministic_output(self, wave_candles):
        a = engine_with().analyze(wave_candles, symbol="x", nav=10000.0, now=datetime(2026, 1, 1, 10, 0))
        b = engine_with().analyze(wave_candles, symbol="x", nav=10000.0, now=datetime(2026, 1, 1, 10, 0))
        assert a.to_dict() == b.to_dict()

    def test_to_dict_is_json_friendly(self, rising_candles):
        import json

        result = engine_with().analyze(rising_candles, symbol="x", nav=10000.0)
        payload = json.loads(json.dumps(result.to_dict(), ensure_ascii=False))
        assert payload["action"] == result.action
        assert len(payload["reasons"]) == 11
