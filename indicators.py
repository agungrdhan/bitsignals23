"""
indicators.py
Self-contained indicator math (no pandas-ta dependency, no numpy version lock).
Every function takes a pandas DataFrame with columns: open, high, low, close, volume.
Returns either a Series or a scalar/dict for the latest reading.
"""
import numpy as np
import pandas as pd


# ----------------------------------------------------------------------
# Primitives
# ----------------------------------------------------------------------
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    tr = pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return tr


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / n, adjust=False).mean()


# ----------------------------------------------------------------------
# TREND family
# ----------------------------------------------------------------------
def ema_stack(df, fast=20, mid=50, slow=200):
    """Return +1 bullish stack, -1 bearish stack, 0 mixed."""
    c = df["close"]
    ef, em, es = ema(c, fast).iloc[-1], ema(c, mid).iloc[-1], ema(c, slow).iloc[-1]
    price = c.iloc[-1]
    if price > ef > em > es:
        return 1, f"price>{fast}>{mid}>{slow} (clean uptrend)"
    if price < ef < em < es:
        return -1, f"price<{fast}<{mid}<{slow} (clean downtrend)"
    return 0, "EMAs interleaved (no clean trend)"


def macd(df, fast=12, slow=26, signal=9):
    c = df["close"]
    line = ema(c, fast) - ema(c, slow)
    sig = ema(line, signal)
    hist = line - sig
    cross = 0
    if hist.iloc[-1] > 0 and hist.iloc[-2] <= 0:
        cross = 1
    elif hist.iloc[-1] < 0 and hist.iloc[-2] >= 0:
        cross = -1
    direction = 1 if hist.iloc[-1] > 0 else -1
    return direction, cross, hist.iloc[-1]


def adx(df, n=14):
    """Average Directional Index — trend STRENGTH (not direction)."""
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(df)
    atr_ = tr.ewm(alpha=1 / n, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / atr_
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / atr_
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx_val = dx.ewm(alpha=1 / n, adjust=False).mean().iloc[-1]
    di_dir = 1 if plus_di.iloc[-1] > minus_di.iloc[-1] else -1
    return adx_val, di_dir


def supertrend(df, n=10, mult=3.0):
    hl2 = (df["high"] + df["low"]) / 2
    a = atr(df, n)
    upper = hl2 + mult * a
    lower = hl2 - mult * a
    close = df["close"]
    st = pd.Series(index=df.index, dtype=float)
    dir_ = pd.Series(index=df.index, dtype=int)
    dir_.iloc[0] = 1
    for i in range(1, len(df)):
        if close.iloc[i] > upper.iloc[i - 1]:
            dir_.iloc[i] = 1
        elif close.iloc[i] < lower.iloc[i - 1]:
            dir_.iloc[i] = -1
        else:
            dir_.iloc[i] = dir_.iloc[i - 1]
            if dir_.iloc[i] == 1:
                lower.iloc[i] = max(lower.iloc[i], lower.iloc[i - 1])
            else:
                upper.iloc[i] = min(upper.iloc[i], upper.iloc[i - 1])
    return int(dir_.iloc[-1])


def ichimoku_signal(df):
    h, l, c = df["high"], df["low"], df["close"]
    conv = (h.rolling(9).max() + l.rolling(9).min()) / 2
    base = (h.rolling(26).max() + l.rolling(26).min()) / 2
    span_a = ((conv + base) / 2).shift(26)
    span_b = ((h.rolling(52).max() + l.rolling(52).min()) / 2).shift(26)
    price = c.iloc[-1]
    cloud_top = max(span_a.iloc[-1], span_b.iloc[-1])
    cloud_bot = min(span_a.iloc[-1], span_b.iloc[-1])
    if price > cloud_top:
        return 1
    if price < cloud_bot:
        return -1
    return 0


# ----------------------------------------------------------------------
# MOMENTUM family
# ----------------------------------------------------------------------
def rsi(df, n=14):
    d = df["close"].diff()
    gain = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).iloc[-1]


def stoch_rsi(df, n=14, k=3, d=3):
    d_ = df["close"].diff()
    gain = d_.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-d_.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    r = 100 - 100 / (1 + rs)
    mn, mx = r.rolling(n).min(), r.rolling(n).max()
    stoch = 100 * (r - mn) / (mx - mn).replace(0, np.nan)
    kline = stoch.rolling(k).mean()
    return kline.iloc[-1]


def cci(df, n=20):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    ma = tp.rolling(n).mean()
    md = (tp - ma).abs().rolling(n).mean()
    return ((tp - ma) / (0.015 * md)).iloc[-1]


def williams_r(df, n=14):
    hh = df["high"].rolling(n).max()
    ll = df["low"].rolling(n).min()
    return (-100 * (hh - df["close"]) / (hh - ll)).iloc[-1]


def momentum_roc(df, n=10):
    return (df["close"].pct_change(n) * 100).iloc[-1]


def mfi(df, n=14):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    mf = tp * df["volume"]
    pos = mf.where(tp > tp.shift(1), 0).rolling(n).sum()
    neg = mf.where(tp < tp.shift(1), 0).rolling(n).sum()
    mr = pos / neg.replace(0, np.nan)
    return (100 - 100 / (1 + mr)).iloc[-1]


def rsi_divergence(df, rsi_n=14, swing_n=3, lookback=50):
    """
    Regular RSI divergence between price swing pivots.
    Bearish: price HH but RSI LH → exhaustion SHORT signal (-0.75)
    Bullish: price LL but RSI HL → exhaustion LONG signal  (+0.75)

    swing_n : bars each side required to confirm a local pivot
    lookback: bars to search for swing pairs
    """
    closes = df["close"].values
    highs  = df["high"].values
    lows   = df["low"].values
    n      = len(df)

    if n < rsi_n + lookback + swing_n:
        return 0.0, "No RSI divergence"

    # Wilder EMA RSI series
    delta  = np.diff(closes)
    gains  = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)
    alpha  = 1.0 / rsi_n
    avg_g  = np.zeros(n)
    avg_l  = np.zeros(n)
    avg_g[rsi_n] = gains[:rsi_n].mean()
    avg_l[rsi_n] = losses[:rsi_n].mean()
    for i in range(rsi_n + 1, n):
        avg_g[i] = alpha * gains[i - 1] + (1 - alpha) * avg_g[i - 1]
        avg_l[i] = alpha * losses[i - 1] + (1 - alpha) * avg_l[i - 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = np.where(avg_l > 0, avg_g / avg_l, 100.0)
    rsi_s = 100 - 100 / (1 + rs)
    rsi_s[:rsi_n] = 50

    # Pivot search window — need swing_n bars confirmed after each pivot
    s_start = max(rsi_n + swing_n, n - lookback)
    s_end   = n - swing_n - 1

    swing_highs, swing_lows = [], []
    for i in range(s_start, s_end + 1):
        window_h = highs[i - swing_n : i + swing_n + 1]
        window_l = lows[i  - swing_n : i + swing_n + 1]
        if highs[i] == window_h.max():
            swing_highs.append(i)
        if lows[i] == window_l.min():
            swing_lows.append(i)

    # Bearish divergence: price makes higher high, RSI makes lower high
    if len(swing_highs) >= 2:
        sh_prev, sh_curr = swing_highs[-2], swing_highs[-1]
        if highs[sh_curr] > highs[sh_prev] and rsi_s[sh_curr] < rsi_s[sh_prev]:
            gap = rsi_s[sh_prev] - rsi_s[sh_curr]
            return -0.75, f"Bearish RSI div — price HH, RSI -{gap:.1f}pts"

    # Bullish divergence: price makes lower low, RSI makes higher low
    if len(swing_lows) >= 2:
        sl_prev, sl_curr = swing_lows[-2], swing_lows[-1]
        if lows[sl_curr] < lows[sl_prev] and rsi_s[sl_curr] > rsi_s[sl_prev]:
            gap = rsi_s[sl_curr] - rsi_s[sl_prev]
            return 0.75, f"Bullish RSI div — price LL, RSI +{gap:.1f}pts"

    return 0.0, "No RSI divergence"


# ----------------------------------------------------------------------
# VOLATILITY family
# ----------------------------------------------------------------------
def bollinger(df, n=20, k=2):
    c = df["close"]
    ma = c.rolling(n).mean()
    sd = c.rolling(n).std()
    upper, lower = ma + k * sd, ma - k * sd
    price = c.iloc[-1]
    width = (upper.iloc[-1] - lower.iloc[-1]) / ma.iloc[-1]
    pctb = (price - lower.iloc[-1]) / (upper.iloc[-1] - lower.iloc[-1])
    return pctb, width


def keltner_break(df, n=20, mult=2):
    c = df["close"]
    ma = ema(c, n)
    a = atr(df, n)
    upper, lower = ma + mult * a, ma - mult * a
    price = c.iloc[-1]
    if price > upper.iloc[-1]:
        return 1
    if price < lower.iloc[-1]:
        return -1
    return 0


def atr_pct(df, n=14):
    return (atr(df, n).iloc[-1] / df["close"].iloc[-1]) * 100


def bb_squeeze(df, n=20):
    """Bollinger inside Keltner = squeeze = volatility compression -> breakout pending."""
    c = df["close"]
    ma = c.rolling(n).mean()
    sd = c.rolling(n).std()
    bb_u, bb_l = ma + 2 * sd, ma - 2 * sd
    kc = atr(df, n)
    kc_u, kc_l = ema(c, n) + 1.5 * kc, ema(c, n) - 1.5 * kc
    return bool(bb_u.iloc[-1] < kc_u.iloc[-1] and bb_l.iloc[-1] > kc_l.iloc[-1])


def bb_squeeze_breakout(df, n=20, lookback=8):
    """
    Detects when a BB squeeze releases with directional conviction.

    A squeeze is ON when BB is inside the Keltner Channel (low volatility).
    A breakout occurs when the squeeze releases AND price has moved to one side
    of the midband (EMA20), telling us who won the compression.

    Returns: (score: int -1/0/1, note: str)
      +1 = bullish breakout from squeeze
      -1 = bearish breakdown from squeeze
       0 = no recent squeeze release
    """
    if len(df) < n + lookback + 2:
        return 0, "Insufficient data"

    c    = df["close"]
    ma   = c.rolling(n).mean()
    sd   = c.rolling(n).std()
    bb_u = ma + 2 * sd
    bb_l = ma - 2 * sd
    kc   = atr(df, n)
    mid  = ema(c, n)
    kc_u = mid + 1.5 * kc
    kc_l = mid - 1.5 * kc

    # Squeeze state for the last (lookback+1) bars — current bar is last
    n_bars = len(df)
    history = [
        bool(bb_u.iloc[i] < kc_u.iloc[i] and bb_l.iloc[i] > kc_l.iloc[i])
        for i in range(n_bars - lookback - 1, n_bars)
    ]
    current_squeeze = history[-1]
    prior_had_squeeze = any(history[:-1])

    if current_squeeze or not prior_had_squeeze:
        return 0, "No squeeze breakout"

    # Squeeze released — direction = current close vs midband
    price = float(c.iloc[-1])
    pivot = float(mid.iloc[-1])
    if price > pivot:
        return 1, f"Squeeze breakout UP (price above mid {pivot:.2f})"
    return -1, f"Squeeze breakout DOWN (price below mid {pivot:.2f})"


def bb_consecutive_walk(df, n=20, min_walk=4, lookback=15):
    """
    Counts how many of the MOST RECENT bars touch or exceed the same band
    without interruption. Any part of the candle counts — body OR wick,
    bullish OR bearish candle.

    Touch condition:
      Upper band walk: bar HIGH >= upper band  (wick or body at/above band)
      Lower band walk: bar LOW  <= lower band  (wick or body at/below band)

    4+ consecutive touches → Strong Bullish (upper) / Strong Bearish (lower)

    Score scales with streak length:
      4 = 0.80,  5 = 0.90,  6+ = 1.00

    Returns: (score: float in [-1, 1], note: str)
    """
    if len(df) < n + min_walk:
        return 0.0, "Insufficient data"

    highs = df["high"].values
    lows  = df["low"].values
    ma    = df["close"].rolling(n).mean().values
    sd    = df["close"].rolling(n).std().values
    bb_u  = ma + 2 * sd
    bb_l  = ma - 2 * sd
    n_bars = len(df)

    # Walk from current bar backwards — stop at first bar that breaks the run
    consec_above = 0
    for i in range(n_bars - 1, max(n_bars - lookback - 1, n - 1), -1):
        if highs[i] >= bb_u[i]:   # any part of candle touches/exceeds upper band
            consec_above += 1
        else:
            break

    consec_below = 0
    for i in range(n_bars - 1, max(n_bars - lookback - 1, n - 1), -1):
        if lows[i] <= bb_l[i]:    # any part of candle touches/exceeds lower band
            consec_below += 1
        else:
            break

    if consec_above >= min_walk:
        score = min(0.4 + consec_above * 0.1, 1.0)
        return score, f"Walking upper BB — {consec_above} consecutive candles (Strong Bullish)"

    if consec_below >= min_walk:
        score = min(0.4 + consec_below * 0.1, 1.0)
        return -score, f"Walking lower BB — {consec_below} consecutive candles (Strong Bearish)"

    return 0.0, "No band walk"


def bb_reversal_touch(df, n=20, lookback=30):
    """
    Detects two SEPARATE (non-consecutive) episodes of a candle closing outside
    the same Bollinger Band. This signals price is testing and rejecting the
    level — a reversal rather than a breakout.

    Upper band touched twice (non-consecutively) → Bearish reversal
    Lower band touched twice (non-consecutively) → Bullish reversal

    A walk (3+ consecutive) takes priority over this signal.

    Returns: (score: float in [-1, 1], note: str)
    """
    if len(df) < n + 5:
        return 0.0, "Insufficient data"

    cls  = df["close"].values
    ma   = df["close"].rolling(n).mean().values
    sd   = df["close"].rolling(n).std().values
    bb_u = ma + 2 * sd
    bb_l = ma - 2 * sd
    n_bars = len(df)
    start  = max(0, n_bars - lookback)

    # Count separate touch episodes (consecutive closes count as one episode)
    upper_episodes, lower_episodes = 0, 0
    in_upper, in_lower = False, False
    currently_upper, currently_lower = False, False

    for i in range(start, n_bars):
        above = cls[i] >= bb_u[i]
        below = cls[i] <= bb_l[i]

        if above and not in_upper:
            upper_episodes += 1
            in_upper = True
        elif not above:
            in_upper = False

        if below and not in_lower:
            lower_episodes += 1
            in_lower = True
        elif not below:
            in_lower = False

    currently_upper = in_upper   # is the current bar part of a touch?
    currently_lower = in_lower

    # Reversal fires when: 2+ separate touch episodes AND current bar is the
    # latest touch (or just came off it) — but NOT if still in a walk (≥3 consec)
    if upper_episodes >= 2 and currently_upper:
        return -0.8, f"Double touch upper BB ({upper_episodes} episodes) — reversal Short"

    if lower_episodes >= 2 and currently_lower:
        return 0.8, f"Double touch lower BB ({lower_episodes} episodes) — reversal Long"

    return 0.0, "No reversal touch pattern"


# ----------------------------------------------------------------------
# VOLUME family
# ----------------------------------------------------------------------
def obv_slope(df, n=20):
    obv = (np.sign(df["close"].diff()) * df["volume"]).fillna(0).cumsum()
    slope = obv.iloc[-1] - obv.iloc[-n]
    return 1 if slope > 0 else -1, slope


def cvd_proxy(df, n=20):
    """Cumulative volume delta proxy from candle bodies (real CVD needs trade data)."""
    body = df["close"] - df["open"]
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    delta = (body / rng) * df["volume"]
    cvd = delta.fillna(0).cumsum()
    return 1 if cvd.iloc[-1] - cvd.iloc[-n] > 0 else -1


def volume_spike(df, n=20, mult=2.0):
    avg = df["volume"].rolling(n).mean().iloc[-2]
    return df["volume"].iloc[-1] > mult * avg, df["volume"].iloc[-1] / avg


def vwap_signal(df):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    vwap = (tp * df["volume"]).cumsum() / df["volume"].cumsum()
    return 1 if df["close"].iloc[-1] > vwap.iloc[-1] else -1


# ----------------------------------------------------------------------
# STRUCTURE family (S&R via fractal/pivot clustering)
# ----------------------------------------------------------------------
def fractal_levels(df, left=2, right=2):
    highs, lows = [], []
    h, l = df["high"].values, df["low"].values
    for i in range(left, len(df) - right):
        if h[i] == max(h[i - left:i + right + 1]):
            highs.append(h[i])
        if l[i] == min(l[i - left:i + right + 1]):
            lows.append(l[i])
    return highs, lows


def nearest_sr(df, tol=0.005):
    highs, lows = fractal_levels(df)
    price = df["close"].iloc[-1]
    res = [x for x in highs if x > price]
    sup = [x for x in lows if x < price]
    nearest_res = min(res) if res else None
    nearest_sup = max(sup) if sup else None
    near_res = nearest_res and abs(nearest_res - price) / price < tol
    near_sup = nearest_sup and abs(price - nearest_sup) / price < tol
    return nearest_sup, nearest_res, bool(near_sup), bool(near_res)


def higher_highs_lows(df, lookback=20):
    """Market structure: +1 = HH/HL (uptrend structure), -1 = LH/LL."""
    h = df["high"].rolling(5).max()
    l = df["low"].rolling(5).min()
    hh = h.iloc[-1] > h.iloc[-lookback]
    hl = l.iloc[-1] > l.iloc[-lookback]
    lh = h.iloc[-1] < h.iloc[-lookback]
    ll = l.iloc[-1] < l.iloc[-lookback]
    if hh and hl:
        return 1
    if lh and ll:
        return -1
    return 0


# ----------------------------------------------------------------------
# CANDLESTICK PATTERNS  (TA-Lib backed)
# ----------------------------------------------------------------------
def candle_patterns(df, direction=None):
    """
    Detect the 14 reversal patterns using TA-Lib on the last candle of df.
    direction: "LONG" → only bullish patterns, "SHORT" → only bearish, None → all.
    Returns (detected: list[str], signal: int) — +1 bullish, -1 bearish, 0 neutral.
    """
    import talib
    o = df["open"].values.astype(float)
    h = df["high"].values.astype(float)
    l = df["low"].values.astype(float)
    c = df["close"].values.astype(float)

    CHECKS = [
        # (talib_func,          display_name,          side)
        (talib.CDLHAMMER,           "Hammer",               "bull"),
        (talib.CDLINVERTEDHAMMER,   "Inverted Hammer",      "bull"),
        (talib.CDLENGULFING,        "Bullish Engulfing",    "bull"),  # >0
        (talib.CDLPIERCING,         "Piercing Line",        "bull"),
        (talib.CDLHARAMI,           "Bullish Harami",       "bull"),  # >0
        (talib.CDLMORNINGSTAR,      "Morning Star",         "bull"),
        (talib.CDLMORNINGDOJISTAR,  "Morning Doji Star",    "bull"),
        (talib.CDL3WHITESOLDIERS,   "Three White Soldiers", "bull"),
        (talib.CDLSHOOTINGSTAR,     "Shooting Star",        "bear"),
        (talib.CDLEVENINGSTAR,      "Evening Star",         "bear"),
        (talib.CDLEVENINGDOJISTAR,  "Evening Doji Star",    "bear"),
        (talib.CDLHANGINGMAN,       "Hanging Man",          "bear"),
        (talib.CDLDARKCLOUDCOVER,   "Dark Cloud Cover",     "bear"),
        (talib.CDLENGULFING,        "Bearish Engulfing",    "bear"),  # <0
        (talib.CDLHARAMI,           "Bearish Harami",       "bear"),  # <0
        (talib.CDL3BLACKCROWS,      "Three Black Crows",    "bear"),
    ]

    detected = []
    for fn, name, side in CHECKS:
        result = fn(o, h, l, c)
        # Scan newest→oldest so the first hit gets the most recent label
        for ago in range(1, 4):          # ago=1 → result[-1] (latest bar)
            val = result[-ago]
            if side == "bull" and val > 0:
                label = name if ago == 1 else f"{name} ({ago}c ago)"
                detected.append(label)
                break
            elif side == "bear" and val < 0:
                label = name if ago == 1 else f"{name} ({ago}c ago)"
                detected.append(label)
                break

    # Remove duplicates that share a TA-Lib function (Engulfing / Harami)
    seen = set()
    detected = [p for p in detected if not (p in seen or seen.add(p))]

    BULLISH_NAMES = {"Hammer", "Inverted Hammer", "Bullish Engulfing", "Piercing Line",
                     "Bullish Harami", "Morning Star", "Morning Doji Star", "Three White Soldiers"}
    BEARISH_NAMES = {"Shooting Star", "Evening Star", "Evening Doji Star", "Hanging Man",
                     "Dark Cloud Cover", "Bearish Engulfing", "Bearish Harami", "Three Black Crows"}

    def _base(label):
        return label.split(" (")[0]  # strip " (2c ago)" suffix for set lookup

    if direction == "LONG":
        detected = [p for p in detected if _base(p) in BULLISH_NAMES]
    elif direction == "SHORT":
        detected = [p for p in detected if _base(p) in BEARISH_NAMES]

    signal = 1 if any(_base(p) in BULLISH_NAMES for p in detected) else \
            -1 if detected else 0
    return detected, signal
