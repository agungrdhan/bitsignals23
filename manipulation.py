"""
manipulation.py
Heuristic market-manipulation / anomaly detection for BTC.

IMPORTANT HONESTY NOTE:
These are *heuristics*, not proof. Real manipulation detection by regulators uses
order-by-order trade data, wash-trade graph analysis, and cross-exchange feeds.
From public OHLCV + funding + open interest you can only flag *suspicious patterns*:
liquidation-hunt wicks, spoofing-like spikes, stop runs, funding/price divergence.
Treat every flag as "be cautious here," not "manipulation confirmed."
"""
import numpy as np
import pandas as pd
from indicators import atr, true_range


def wick_hunt(df, n=20, wick_ratio=2.0):
    """Long wick rejecting a level on high volume = likely stop/liquidity hunt."""
    last = df.iloc[-1]
    body = abs(last["close"] - last["open"])
    upper_wick = last["high"] - max(last["close"], last["open"])
    lower_wick = min(last["close"], last["open"]) - last["low"]
    avg_vol = df["volume"].rolling(n).mean().iloc[-2]
    vol_hot = last["volume"] > 1.5 * avg_vol
    flags = []
    if body > 0:
        if upper_wick > wick_ratio * body and vol_hot:
            flags.append(("upper_wick_hunt", "Long upper wick + volume — buy-side liquidity grab, bearish trap risk"))
        if lower_wick > wick_ratio * body and vol_hot:
            flags.append(("lower_wick_hunt", "Long lower wick + volume — sell-side liquidity grab, bullish trap risk"))
    return flags


def volume_anomaly(df, n=50, z=3.0):
    """Statistical volume outlier — possible wash trading or coordinated push."""
    v = df["volume"]
    mean, std = v.rolling(n).mean().iloc[-1], v.rolling(n).std().iloc[-1]
    if std == 0 or np.isnan(std):
        return None
    zscore = (v.iloc[-1] - mean) / std
    if zscore > z:
        return ("volume_outlier", f"Volume z-score {zscore:.1f} — abnormal participation, verify before trusting move")
    return None


def price_volume_divergence(df, n=14):
    """Price makes new extreme but volume fades = move not supported / possible fakeout."""
    c, v = df["close"], df["volume"]
    new_high = c.iloc[-1] >= c.rolling(n).max().iloc[-1]
    new_low = c.iloc[-1] <= c.rolling(n).min().iloc[-1]
    vol_fading = v.iloc[-1] < v.rolling(n).mean().iloc[-1]
    if new_high and vol_fading:
        return ("bearish_divergence", "New high on fading volume — weak breakout, reversal/fakeout risk")
    if new_low and vol_fading:
        return ("bullish_divergence", "New low on fading volume — weak breakdown, reversal/fakeout risk")
    return None


def funding_divergence(funding_rate, price_change_pct):
    """Funding extreme against price = crowded positioning, squeeze fuel."""
    if funding_rate is None:
        return None
    flags = []
    if funding_rate > 0.05 and price_change_pct < 0:
        flags.append(("long_squeeze_setup", f"High +funding ({funding_rate:.3f}%) while price drops — overlevered longs, squeeze-down risk"))
    if funding_rate < -0.05 and price_change_pct > 0:
        flags.append(("short_squeeze_setup", f"Negative funding ({funding_rate:.3f}%) while price rises — overlevered shorts, squeeze-up risk"))
    if abs(funding_rate) > 0.1:
        flags.append(("funding_extreme", f"Extreme funding {funding_rate:.3f}% — positioning crowded, mean-reversion pressure"))
    return flags


def stop_run_reversal(df, n=10):
    """Sweeps below recent low then closes back inside = bear trap (and vice versa)."""
    recent_low = df["low"].iloc[-n:-1].min()
    recent_high = df["high"].iloc[-n:-1].max()
    last = df.iloc[-1]
    if last["low"] < recent_low and last["close"] > recent_low:
        return ("bear_trap", "Swept liquidity below support then reclaimed — bullish stop-run reversal")
    if last["high"] > recent_high and last["close"] < recent_high:
        return ("bull_trap", "Swept liquidity above resistance then rejected — bearish stop-run reversal")
    return None


def detect_all(df, funding_rate=None):
    """Aggregate every flag. Returns list of (tag, message) and a 0-100 manipulation-risk score."""
    flags = []
    flags += wick_hunt(df)
    for fn in (volume_anomaly, price_volume_divergence, stop_run_reversal):
        r = fn(df)
        if r:
            flags.append(r)
    price_change = df["close"].pct_change(4).iloc[-1] * 100
    fd = funding_divergence(funding_rate, price_change)
    if fd:
        flags += fd
    # crude risk score: each independent flag adds weight, capped
    risk = min(100, len(flags) * 22)
    return flags, risk
