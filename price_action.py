"""
price_action.py
ICT-based price action signals for XAUUSD (gold) M15 trading.

Concepts implemented:
  FVG   — Fair Value Gap / Imbalance (30% weight)
  OB    — Order Block, last opposing candle before impulse (30%)
  BOS   — Break of Structure / Change of Character (25%)
  EQL   — Equal Highs/Lows liquidity sweeps (10%)
  IB    — Inside Bar compression / breakout (5%)

All detection functions return (score: float in [-1.0, 1.0], note: str).
  +1.0 = strongly bullish signal, -1.0 = strongly bearish, 0.0 = neutral/none.

price_action_score(df) returns the weighted composite.
"""
import numpy as np
import pandas as pd


def _swing_points(df, left=3, right=3):
    """Fractal swing highs and swing lows.  Returns lists of (bar_index, price)."""
    h = df["high"].values
    l = df["low"].values
    highs, lows = [], []
    for i in range(left, len(df) - right):
        window_h = h[i - left: i + right + 1]
        window_l = l[i - left: i + right + 1]
        if h[i] == window_h.max():
            highs.append((i, float(h[i])))
        if l[i] == window_l.min():
            lows.append((i, float(l[i])))
    return highs, lows


# ── Fair Value Gap ────────────────────────────────────────────────────────────

def fair_value_gap(df, lookback=60, prox_pct=0.003):
    """
    Bullish FVG: df[i-1].high < df[i+1].low  (gap left on a bullish impulse)
    Bearish FVG: df[i+1].high < df[i-1].low  (gap left on a bearish impulse)

    Unfilled = no subsequent bar has fully traded through the gap zone.
    Signal when current price is inside or approaching an unfilled gap.
    """
    if len(df) < 5:
        return 0.0, "Insufficient data"

    price = float(df["close"].iloc[-1])
    n     = len(df)
    start = max(1, n - lookback - 1)

    bull_fvgs = []   # (fvg_low, fvg_high)  — act as support
    bear_fvgs = []   # (fvg_low, fvg_high)  — act as resistance

    for i in range(start, n - 1):
        h_prev = float(df["high"].iloc[i - 1])
        l_prev = float(df["low"].iloc[i - 1])
        h_next = float(df["high"].iloc[i + 1])
        l_next = float(df["low"].iloc[i + 1])

        if h_prev < l_next:          # bullish FVG
            flo, fhi = h_prev, l_next
            future_lows = df["low"].iloc[i + 1:].values
            if not np.any(future_lows < flo):   # unfilled: no low traded below the gap
                bull_fvgs.append((flo, fhi))

        if l_prev > h_next:          # bearish FVG
            flo, fhi = h_next, l_prev
            future_highs = df["high"].iloc[i + 1:].values
            if not np.any(future_highs > fhi):  # unfilled: no high traded above the gap
                bear_fvgs.append((flo, fhi))

    # Most recent FVG is highest priority
    for flo, fhi in reversed(bull_fvgs):
        if flo <= price <= fhi:
            return 1.0, f"In bullish FVG {flo:.2f}-{fhi:.2f} (support)"
        if price > fhi and (price - fhi) / fhi < prox_pct:
            return 0.6, f"Just above bullish FVG {flo:.2f}-{fhi:.2f}"

    for flo, fhi in reversed(bear_fvgs):
        if flo <= price <= fhi:
            return -1.0, f"In bearish FVG {flo:.2f}-{fhi:.2f} (resistance)"
        if price < flo and (flo - price) / flo < prox_pct:
            return -0.6, f"Just below bearish FVG {flo:.2f}-{fhi:.2f}"

    return 0.0, "No active FVG near price"


# ── Order Block ───────────────────────────────────────────────────────────────

def order_block(df, lookback=50, impulse_bars=3, min_move_pct=0.003):
    """
    Bullish OB : last bearish candle before `impulse_bars` consecutive bullish
                 candles with a net up-move ≥ min_move_pct.
    Bearish OB : last bullish candle before `impulse_bars` consecutive bearish
                 candles with a net down-move ≥ min_move_pct.

    Signal when current price is inside or touching the OB body.
    """
    if len(df) < lookback + impulse_bars + 2:
        return 0.0, "Insufficient data"

    price = float(df["close"].iloc[-1])
    n     = len(df)
    tol   = 0.003   # 0.3% proximity if price hasn't reached the OB yet

    bull_obs = []   # (ob_low, ob_high)
    bear_obs = []

    for i in range(1, min(lookback, n - impulse_bars - 1)):
        j     = n - 1 - i - impulse_bars   # anchor bar
        if j < 1:
            break
        anchor = df.iloc[j]
        seq    = df.iloc[j + 1: j + 1 + impulse_bars]

        # Bullish OB: bearish anchor → bullish impulse
        if anchor["close"] < anchor["open"]:
            all_up   = all(seq["close"].values > seq["open"].values)
            net_move = (float(seq["close"].iloc[-1]) - float(anchor["close"])) / float(anchor["close"])
            if all_up and net_move >= min_move_pct:
                ob_lo = float(min(anchor["open"], anchor["close"]))
                ob_hi = float(max(anchor["open"], anchor["close"]))
                if ob_hi < price:   # OB must sit below current price to be support
                    bull_obs.append((ob_lo, ob_hi))

        # Bearish OB: bullish anchor → bearish impulse
        if anchor["close"] > anchor["open"]:
            all_dn   = all(seq["close"].values < seq["open"].values)
            net_move = (float(anchor["close"]) - float(seq["close"].iloc[-1])) / float(anchor["close"])
            if all_dn and net_move >= min_move_pct:
                ob_lo = float(min(anchor["open"], anchor["close"]))
                ob_hi = float(max(anchor["open"], anchor["close"]))
                if ob_lo > price:   # OB must sit above current price to be resistance
                    bear_obs.append((ob_lo, ob_hi))

    for ob_lo, ob_hi in reversed(bull_obs):
        if ob_lo <= price <= ob_hi:
            return 1.0, f"Price in bullish OB {ob_lo:.2f}-{ob_hi:.2f}"
        if ob_hi < price and (price - ob_hi) / ob_hi < tol:
            return 0.7, f"Touching bullish OB {ob_lo:.2f}-{ob_hi:.2f}"

    for ob_lo, ob_hi in reversed(bear_obs):
        if ob_lo <= price <= ob_hi:
            return -1.0, f"Price in bearish OB {ob_lo:.2f}-{ob_hi:.2f}"
        if ob_lo > price and (ob_lo - price) / ob_lo < tol:
            return -0.7, f"Touching bearish OB {ob_lo:.2f}-{ob_hi:.2f}"

    return 0.0, "No order block nearby"


# ── Break of Structure / Change of Character ──────────────────────────────────

def break_of_structure(df, left=3, right=3):
    """
    BOS UP  : current close > most recent swing high → bullish continuation
    BOS DOWN: current close < most recent swing low  → bearish continuation
    CHoCH   : compare consecutive swing pairs to detect HH/HL or LH/LL sequence
    """
    if len(df) < 20:
        return 0.0, "Insufficient data"

    price = float(df["close"].iloc[-1])
    swing_highs, swing_lows = _swing_points(df, left=left, right=right)

    if not swing_highs or not swing_lows:
        return 0.0, "No swing points"

    last_sh = swing_highs[-1][1]
    last_sl = swing_lows[-1][1]

    if price > last_sh:
        return 1.0, f"BOS UP — broke swing high {last_sh:.2f}"
    if price < last_sl:
        return -1.0, f"BOS DOWN — broke swing low {last_sl:.2f}"

    # Structure bias from last two swing pairs
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        prev_sh = swing_highs[-2][1]
        prev_sl = swing_lows[-2][1]
        hh = last_sh > prev_sh
        hl = last_sl > prev_sl
        lh = last_sh < prev_sh
        ll = last_sl < prev_sl

        if hh and hl:
            return 0.7, "HH/HL — bullish structure"
        if lh and ll:
            return -0.7, "LH/LL — bearish structure"
        if hh:
            return 0.2, "HH but LL — choppy"
        if lh:
            return -0.2, "LH but HL — choppy"

    return 0.0, "Ranging structure"


# ── Equal Highs / Equal Lows (Liquidity) ─────────────────────────────────────

def equal_highs_lows(df, lookback=80, eq_tol=0.002, left=2, right=2):
    """
    Equal highs/lows mark liquidity pools where sell-stops and buy-stops accumulate.

    Swept equal highs (wick above, close below) → bearish reversal signal.
    Swept equal lows  (wick below, close above) → bullish reversal signal.
    Approaching equal highs → mild bearish warning.
    Approaching equal lows  → mild bullish warning.
    """
    if len(df) < 20:
        return 0.0, "Insufficient data"

    price   = float(df["close"].iloc[-1])
    last_hi = float(df["high"].iloc[-1])
    last_lo = float(df["low"].iloc[-1])

    window = df.iloc[max(0, len(df) - lookback):]
    swing_highs, swing_lows = _swing_points(window, left=left, right=right)

    # Find clusters of equal highs
    eq_highs = []
    for i, (_, h1) in enumerate(swing_highs):
        for _, h2 in swing_highs[i + 1:]:
            if abs(h1 - h2) / h1 < eq_tol:
                eq_highs.append((h1 + h2) / 2)

    # Find clusters of equal lows
    eq_lows = []
    for i, (_, l1) in enumerate(swing_lows):
        for _, l2 in swing_lows[i + 1:]:
            if abs(l1 - l2) / l1 < eq_tol:
                eq_lows.append((l1 + l2) / 2)

    for lvl in eq_highs:
        if last_hi > lvl and price < lvl:           # swept above, closed below
            return -0.9, f"Equal highs swept {lvl:.2f} — bearish reversal"
        if price < lvl and (lvl - price) / lvl < eq_tol * 3:
            return -0.4, f"Approaching equal highs {lvl:.2f}"

    for lvl in eq_lows:
        if last_lo < lvl and price > lvl:           # swept below, closed above
            return 0.9, f"Equal lows swept {lvl:.2f} — bullish reversal"
        if price > lvl and (price - lvl) / lvl < eq_tol * 3:
            return 0.4, f"Approaching equal lows {lvl:.2f}"

    return 0.0, "No liquidity levels nearby"


# ── Inside Bar ────────────────────────────────────────────────────────────────

def inside_bar(df):
    """
    Inside bar: a bar whose entire range sits inside the prior bar.
    Signals compression before a directional move.

    - If the bar before the current one was an inside bar and current broke out → signal
    - If the current bar itself is an inside bar → mild bias from the mother bar
    """
    if len(df) < 4:
        return 0.0, "Insufficient data"

    curr  = df.iloc[-1]
    prev  = df.iloc[-2]
    prior = df.iloc[-3]

    # Case 1: prev was an inside bar; current bar broke out
    if float(prev["high"]) < float(prior["high"]) and float(prev["low"]) > float(prior["low"]):
        if float(curr["close"]) > float(prior["high"]):
            return 0.8, f"IB breakout UP above {float(prior['high']):.2f}"
        if float(curr["close"]) < float(prior["low"]):
            return -0.8, f"IB breakout DOWN below {float(prior['low']):.2f}"
        return 0.0, "Inside bar — awaiting breakout"

    # Case 2: current bar is itself an inside bar → mild directional lean from mother bar
    if float(curr["high"]) < float(prev["high"]) and float(curr["low"]) > float(prev["low"]):
        if float(prev["close"]) > float(prev["open"]):
            return 0.3, "Inside bar — bullish mother bar compression"
        return -0.3, "Inside bar — bearish mother bar compression"

    return 0.0, "No inside bar"


# ── Composite Score ───────────────────────────────────────────────────────────

PA_WEIGHTS = {
    "fvg": 0.30,
    "ob":  0.30,
    "bos": 0.25,
    "eql": 0.10,
    "ib":  0.05,
}


def price_action_score(df):
    """
    Composite PA score for XAUUSD M15.
    Returns (score [-1, 1], breakdown dict).
    """
    results = {}
    for name, fn in [("fvg", fair_value_gap), ("ob", order_block),
                     ("bos", break_of_structure), ("eql", equal_highs_lows),
                     ("ib", inside_bar)]:
        try:
            results[name] = fn(df)
        except Exception as e:
            results[name] = (0.0, f"Error: {e}")

    score = sum(results[k][0] * PA_WEIGHTS[k] for k in PA_WEIGHTS)
    score = max(-1.0, min(1.0, score))

    return score, {k: results[k][1] for k in PA_WEIGHTS}
