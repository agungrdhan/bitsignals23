"""
engine.py
The brain. Aggregates all indicators into:
  - a directional score and confidence %
  - trend-follow vs reversal classification
  - suggested position duration
  - manipulation risk overlay
  - human-readable reasoning per indicator

Design principle: indicators are grouped into FAMILIES and each family votes once
(weighted), so 6 redundant momentum indicators don't drown out 1 trend signal.
This is what makes "confidence" mean something instead of noise-averaging.
"""
import numpy as np
import indicators as ind
import manipulation as manip


# Per-indicator weights *within* their family. Tune from your own backtests.
WEIGHTS = {
    "trend":      {"ema_stack": 2.0, "macd": 1.0, "adx": 1.5, "supertrend": 1.5, "ichimoku": 1.0},
    "momentum":   {"rsi": 1.0, "stochrsi": 0.8, "cci": 0.7, "williams": 0.6, "roc": 0.6, "mfi": 0.9, "rsi_div": 0.9},
    "volatility": {"bbands": 0.8, "keltner": 0.8, "squeeze": 1.2},
    "volume":     {"obv": 1.2, "cvd": 1.0, "vwap": 1.0, "vol_spike": 0.6},
    "structure":  {"sr": 1.5, "hhll": 1.5},
}
# How much each FAMILY counts toward the final score.
FAMILY_WEIGHT = {"trend": 0.32, "momentum": 0.22, "volatility": 0.10, "volume": 0.18, "structure": 0.18}


def _norm(votes):
    """Weighted vote dict -> net score in [-1, 1] and the raw breakdown."""
    total_w = sum(abs(w) for w in votes.values())
    if total_w == 0:
        return 0.0
    return sum(votes.values()) / total_w


def analyze_timeframe(df, funding_rate=None):
    reasons = {"trend": [], "momentum": [], "volatility": [], "volume": [], "structure": []}
    votes = {k: {} for k in reasons}
    w = WEIGHTS

    # ---- TREND ----
    s, txt = ind.ema_stack(df)
    votes["trend"]["ema_stack"] = s * w["trend"]["ema_stack"]; reasons["trend"].append(f"EMA stack: {txt}")
    d, cross, hist = ind.macd(df)
    votes["trend"]["macd"] = d * w["trend"]["macd"]; reasons["trend"].append(f"MACD {'bull' if d>0 else 'bear'}{' (fresh cross)' if cross else ''}")
    adx_val, di_dir = ind.adx(df)
    adx_strength = min(adx_val / 25.0, 1.0)  # <25 weak, >25 trending
    votes["trend"]["adx"] = di_dir * w["trend"]["adx"] * adx_strength
    reasons["trend"].append(f"ADX {adx_val:.0f} ({'trending' if adx_val>25 else 'weak/choppy'}), DI {'+'if di_dir>0 else '-'}")
    st = ind.supertrend(df); votes["trend"]["supertrend"] = st * w["trend"]["supertrend"]
    reasons["trend"].append(f"Supertrend {'long' if st>0 else 'short'}")
    ich = ind.ichimoku_signal(df); votes["trend"]["ichimoku"] = ich * w["trend"]["ichimoku"]
    reasons["trend"].append(f"Ichimoku {'above' if ich>0 else 'below' if ich<0 else 'inside'} cloud")

    # ---- MOMENTUM ----
    r = ind.rsi(df); rv = 1 if r < 30 else -1 if r > 70 else (r - 50) / 50
    # NOTE: at extremes RSI is mean-reversion (oversold=bullish); mid-range it's momentum
    votes["momentum"]["rsi"] = rv * w["momentum"]["rsi"]; reasons["momentum"].append(f"RSI {r:.0f}")
    sr = ind.stoch_rsi(df); srv = 1 if sr < 20 else -1 if sr > 80 else 0
    votes["momentum"]["stochrsi"] = srv * w["momentum"]["stochrsi"]; reasons["momentum"].append(f"StochRSI {sr:.0f}")
    cci = ind.cci(df); cciv = -1 if cci > 100 else 1 if cci < -100 else cci / 100
    votes["momentum"]["cci"] = cciv * w["momentum"]["cci"]; reasons["momentum"].append(f"CCI {cci:.0f}")
    wr = ind.williams_r(df); wrv = 1 if wr < -80 else -1 if wr > -20 else 0
    votes["momentum"]["williams"] = wrv * w["momentum"]["williams"]; reasons["momentum"].append(f"Williams%R {wr:.0f}")
    roc = ind.momentum_roc(df); votes["momentum"]["roc"] = np.tanh(roc / 5) * w["momentum"]["roc"]
    reasons["momentum"].append(f"ROC {roc:+.1f}%")
    m = ind.mfi(df); mv = 1 if m < 20 else -1 if m > 80 else (m - 50) / 50
    votes["momentum"]["mfi"] = mv * w["momentum"]["mfi"]; reasons["momentum"].append(f"MFI {m:.0f}")
    div_s, div_note = ind.rsi_divergence(df)
    votes["momentum"]["rsi_div"] = div_s * w["momentum"]["rsi_div"]
    if div_s != 0.0:
        reasons["momentum"].append(div_note)

    # ---- VOLATILITY ----
    pctb, width   = ind.bollinger(df)
    walk_s, walk_note = ind.bb_consecutive_walk(df)
    rev_s,  rev_note  = ind.bb_reversal_touch(df)

    if abs(walk_s) >= 0.70:
        # 3+ consecutive closes at a band → strong trend continuation
        bbv       = walk_s
        bb_reason = f"BB: {walk_note}"
    elif rev_s != 0.0 and abs(walk_s) < 0.70:
        # 2 separate non-consecutive band touches → reversal; walk takes priority
        bbv       = rev_s
        bb_reason = f"BB: {rev_note}"
    else:
        # No walk, no reversal touch → %B position (mean reversion in ranging mkt)
        bbv       = 1 if pctb < 0 else -1 if pctb > 1 else (pctb - 0.5) * 2
        bb_reason = f"BB %b {pctb:.2f}"
    votes["volatility"]["bbands"] = bbv * w["volatility"]["bbands"]
    reasons["volatility"].append(bb_reason)

    kb = ind.keltner_break(df); votes["volatility"]["keltner"] = kb * w["volatility"]["keltner"]
    reasons["volatility"].append(f"Keltner {'breakout up' if kb>0 else 'breakdown' if kb<0 else 'inside'}")

    sq = ind.bb_squeeze(df)
    sq_break, sq_note = ind.bb_squeeze_breakout(df)
    votes["volatility"]["squeeze"] = sq_break * w["volatility"]["squeeze"]
    if sq_break != 0:
        reasons["volatility"].append(f"Squeeze: {sq_note}")
    else:
        reasons["volatility"].append("Squeeze ON — breakout pending" if sq else "No squeeze")

    # ---- VOLUME ----
    obv_dir, _ = ind.obv_slope(df); votes["volume"]["obv"] = obv_dir * w["volume"]["obv"]
    reasons["volume"].append(f"OBV slope {'up' if obv_dir>0 else 'down'}")
    cvd = ind.cvd_proxy(df); votes["volume"]["cvd"] = cvd * w["volume"]["cvd"]
    reasons["volume"].append(f"CVD proxy {'buy' if cvd>0 else 'sell'} pressure")
    vw = ind.vwap_signal(df); votes["volume"]["vwap"] = vw * w["volume"]["vwap"]
    reasons["volume"].append(f"Price {'above' if vw>0 else 'below'} VWAP")
    spike, ratio = ind.volume_spike(df); votes["volume"]["vol_spike"] = 0
    reasons["volume"].append(f"Volume {ratio:.1f}x avg" + (" SPIKE" if spike else ""))

    # ---- STRUCTURE ----
    sup, res, near_sup, near_res = ind.nearest_sr(df)
    sr_vote = 1 if near_sup else -1 if near_res else 0
    votes["structure"]["sr"] = sr_vote * w["structure"]["sr"]
    reasons["structure"].append(
        f"Nearest S {sup:.0f} / R {res:.0f}" + (" — AT SUPPORT" if near_sup else " — AT RESISTANCE" if near_res else "")
        if sup and res else "S/R: insufficient data")
    hhll = ind.higher_highs_lows(df); votes["structure"]["hhll"] = hhll * w["structure"]["hhll"]
    reasons["structure"].append(f"Structure {'HH/HL (up)' if hhll>0 else 'LH/LL (down)' if hhll<0 else 'ranging'}")

    # ---- aggregate ----
    family_scores = {fam: _norm(v) for fam, v in votes.items()}
    final = sum(family_scores[f] * FAMILY_WEIGHT[f] for f in family_scores)

    flags, manip_risk = manip.detect_all(df, funding_rate)

    return {
        "score": final,                 # -1..1
        "family_scores": family_scores,
        "reasons": reasons,
        "adx": adx_val,
        "squeeze": sq,
        "manip_flags": flags,
        "manip_risk": manip_risk,
        "at_support": near_sup, "at_resistance": near_res,
        "rsi": r, "atr_pct": ind.atr_pct(df),
    }


def trend_or_reversal(tf_results, primary="H1"):
    """
    Decide follow-trend vs reversal using multi-timeframe alignment + structure.
    Logic:
      - If higher TF and primary agree in direction AND ADX strong -> FOLLOW TREND.
      - If primary sits at S/R against the higher-TF trend with momentum extreme
        or a stop-run flag -> REVERSAL candidate.
    """
    htf = tf_results.get("H4", tf_results[primary])
    p = tf_results[primary]
    htf_dir = np.sign(htf["score"])
    p_dir = np.sign(p["score"])

    manip_reversal = any(t in (f[0] for f in p["manip_flags"])
                         for t in ("bear_trap", "bull_trap", "lower_wick_hunt", "upper_wick_hunt"))
    momentum_extreme = p["rsi"] < 25 or p["rsi"] > 75

    if htf_dir == p_dir and htf["adx"] > 22 and abs(p["score"]) > 0.15:
        return "FOLLOW_TREND", f"H4 & {primary} aligned ({'long' if p_dir>0 else 'short'}), ADX {htf['adx']:.0f} confirms strength"
    if (p["at_support"] or p["at_resistance"]) and (momentum_extreme or manip_reversal):
        side = "long" if p["at_support"] else "short"
        return "REVERSAL", f"At {'support' if p['at_support'] else 'resistance'} with " \
            f"{'momentum extreme' if momentum_extreme else 'stop-run flag'} — counter-trend {side} setup"
    if htf_dir != p_dir and abs(p["score"]) > 0.2:
        return "REVERSAL", f"{primary} diverging from H4 trend — early reversal, lower confidence"
    return "NEUTRAL", "No clean trend-follow or reversal edge — stay flat / wait"


def suggest_duration(primary_tf, regime, p):
    """Map regime + volatility to a sensible holding window and timeframe-of-management."""
    if regime == "FOLLOW_TREND" and p["adx"] > 25 and not p["squeeze"]:
        return "Swing (1–5 days)", "Strong trend — let it run, manage on H4 closes; trail with ATR/Supertrend"
    if regime == "REVERSAL":
        return "Scalp/Intraday (2–12 h)", "Counter-trend is fragile — tight stop, take profit at first opposing S/R level"
    if p["squeeze"]:
        return "Wait for breakout, then 4–24 h", "Volatility compressed — no position until squeeze releases with volume"
    if p["adx"] < 20:
        return "Avoid / very short (under 4 h)", "Choppy range — only fade extremes with small size, no swing"
    return "Intraday (4–12 h)", "Moderate conviction — manage actively on M15/H1"


def confidence_from_score(score, manip_risk, family_scores, adx):
    """
    Convert raw score to a confidence %, then PENALISE for:
      - family disagreement (low conviction if families fight each other)
      - manipulation risk
      - weak ADX (choppy)
    Capped at 85 because claiming >85% on BTC direction is dishonest.
    """
    raw = abs(score)
    if raw < 0.08:                             # dead zone -> genuinely no edge
        return round(min(raw * 100, 35), 1)
    # map score magnitude (typical clean signal ~0.3-0.7) onto a 40-85 band
    base = 40 + min(raw / 0.6, 1.0) * 45
    agreement = np.mean([np.sign(v) == np.sign(score) for v in family_scores.values() if v != 0] or [0])
    base *= (0.55 + 0.45 * agreement)          # split families cut confidence hard
    base *= (1 - manip_risk / 250)             # manip risk shaves up to 40%
    if adx < 20:
        base *= 0.85                           # choppy penalty
    return round(min(base, 85), 1)             # 85 hard ceiling — never claim more on BTC


def full_report(tf_results, primary="H1", funding_rate=None):
    p = tf_results[primary]
    direction = "LONG" if p["score"] > 0 else "SHORT" if p["score"] < 0 else "NEUTRAL"
    regime, regime_why = trend_or_reversal(tf_results, primary)
    duration, duration_why = suggest_duration(primary, regime, p)
    conf = confidence_from_score(p["score"], p["manip_risk"], p["family_scores"], p["adx"])
    return {
        "direction": direction,
        "confidence": conf,
        "regime": regime, "regime_reason": regime_why,
        "duration": duration, "duration_reason": duration_why,
        "manip_risk": p["manip_risk"], "manip_flags": p["manip_flags"],
        "family_scores": p["family_scores"],
        "reasons": p["reasons"],
        "atr_pct": p["atr_pct"],
    }
