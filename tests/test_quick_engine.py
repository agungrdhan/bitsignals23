import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pandas as pd
import numpy as np
import pytest


def make_df(n=60):
    """Synthetic 1m OHLCV with clear fractal highs/lows for S/R detection."""
    base = 64000.0
    pattern = (
        [base - 200] * 5 +
        [base - 150] * 5 +
        [base - 100] * 5 +
        [base] * 5 +
        [base + 150] * 5 +
        [base + 100] * 5 +
        [base + 50] * 5 +
        [base] * 5 +
        [base - 80] * 5 +
        [base - 50] * 5 +
        [base] * 5 +
        [base + 200] * 5
    )
    closes = pattern[:n]
    df = pd.DataFrame({
        "open":   [c - 10 for c in closes],
        "high":   [c + 30 for c in closes],
        "low":    [c - 30 for c in closes],
        "close":  closes,
        "volume": [1000.0] * n,
    })
    df.index = pd.date_range("2024-01-01", periods=n, freq="1min")
    return df


# --- calculate_tp_sl tests ---

from quick_engine import calculate_tp_sl


def test_long_tp1_rr_at_least_1_5():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["tp1_rr"] >= 1.5, f"TP1 RR {result['tp1_rr']} is below 1.5"


def test_long_sl_below_entry():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["sl"] < result["entry"]


def test_long_tp1_above_entry():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["tp1"] > result["entry"]


def test_long_tp2_above_tp1():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["tp2"] > result["tp1"]


def test_short_tp1_rr_at_least_1_5():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["tp1_rr"] >= 1.5, f"TP1 RR {result['tp1_rr']} is below 1.5"


def test_short_sl_above_entry():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["sl"] > result["entry"]


def test_short_tp1_below_entry():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["tp1"] < result["entry"]


def test_short_tp2_below_tp1():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["tp2"] < result["tp1"]


# --- format_quick_message tests ---

from quick_engine import format_quick_message


def _make_result(direction="LONG", strength="STRONG", manip_risk=15, atr_fallback=False):
    entry = 64000.0
    sl    = 63820.0
    tp1   = 64270.0
    tp2   = 64540.0
    sl_dist = entry - sl
    return {
        "symbol":     "BTCUSDT",
        "suppressed": False,
        "direction":  direction,
        "confidence": 72.0,
        "trend_meter": {
            "direction":  "▲" if direction == "LONG" else "▼",
            "strength":   strength,
            "adx":        31.0,
            "h4_aligned": True,
        },
        "tf_scores": {
            "H1":  {"score": 0.82},
            "30m": {"score": 0.61},
            "1m":  {"score": 0.34},
        },
        "tp_sl": {
            "entry":   entry,
            "sl":      sl,
            "sl_pct":  (sl  - entry) / entry * 100,
            "tp1":     tp1,
            "tp1_pct": (tp1 - entry) / entry * 100,
            "tp1_rr":  round((tp1 - entry) / sl_dist, 1),
            "tp2":     tp2,
            "tp2_pct": (tp2 - entry) / entry * 100,
            "tp2_rr":  round((tp2 - entry) / sl_dist, 1),
            "sl_atr":  atr_fallback,
            "tp1_atr": atr_fallback,
            "tp2_atr": atr_fallback,
        },
        "regime":      "FOLLOW TREND",
        "manip_risk":  manip_risk,
        "manip_flags": [],
        "funding":     0.0047,
    }


def test_message_contains_symbol():
    assert "BTCUSDT" in format_quick_message("BTCUSDT", _make_result())


def test_message_contains_long():
    assert "LONG" in format_quick_message("BTCUSDT", _make_result("LONG"))


def test_message_contains_short():
    assert "SHORT" in format_quick_message("BTCUSDT", _make_result("SHORT"))


def test_message_contains_sl_tp1_tp2():
    msg = format_quick_message("BTCUSDT", _make_result())
    assert "SL" in msg and "TP1" in msg and "TP2" in msg


def test_message_weak_trend_shows_warning():
    assert "Low conviction" in format_quick_message("BTCUSDT", _make_result(strength="WEAK"))


def test_message_high_manip_risk_shows_warning():
    assert "manipulation risk" in format_quick_message("BTCUSDT", _make_result(manip_risk=60))


def test_message_atr_fallback_labeled():
    assert "ATR est." in format_quick_message("BTCUSDT", _make_result(atr_fallback=True))


def test_message_no_atr_label_when_not_fallback():
    assert "ATR est." not in format_quick_message("BTCUSDT", _make_result(atr_fallback=False))
