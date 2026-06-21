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
