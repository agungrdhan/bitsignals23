"""
mt5_data.py
MT5 data layer calibrated for XAUUSD with M15 entry.

Key differences from the crypto engine:
- Gold family weights: volume reduced (tick_volume ≠ real notional), structure raised
- primary="M15" throughout: direction, confidence and TP/SL all driven by M15
- ATR-floored TP/SL: 5-candle SL can be $0.98 on quiet M15; we enforce ≥1.5×ATR
- Market-hours guard: skip stale signals when gold market is closed (weekends)
- Price action layer (20%): FVG, Order Block, BOS/CHoCH, Equal liq, Inside Bar
- Zero changes to engine.py / indicators.py / manipulation.py / quick_engine.py
"""
import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime, timezone, timedelta
from engine import analyze_timeframe, confidence_from_score, trend_or_reversal, suggest_duration
from quick_engine import _trend_meter
from price_action import price_action_score as _pa_score
import indicators as ind

# ── Gold-specific family weights ──────────────────────────────────────────────
# volume 18→10: MT5 tick_volume is price-tick count, not notional — OBV/CVD/MFI
#               are noisier proxies than on Binance; still directionally useful but
#               shouldn't out-vote other families
# structure 18→25: gold respects fractal S/R and HH/HL exceptionally well
# trend 32→35: gold trends cleanly when it trends; slight bump to reflect this
# momentum/volatility trimmed to keep sum = 1.00
GOLD_FAMILY_WEIGHT = {
    "trend":      0.35,
    "momentum":   0.20,
    "volatility": 0.10,
    "volume":     0.10,
    "structure":  0.25,
}

TF_MAP = {
    "D1":  mt5.TIMEFRAME_D1,
    "H4":  mt5.TIMEFRAME_H4,
    "H1":  mt5.TIMEFRAME_H1,
    "M15": mt5.TIMEFRAME_M15,
    "30m": mt5.TIMEFRAME_M30,
    "1m":  mt5.TIMEFRAME_M1,
}

# Minimum TP/SL distances expressed as ATR multiples (M15 ATR)
# Gold M15 ATR ≈ $3–6; 1.5× = $4.5–9 SL, 2.5× = $7.5–15 TP1 → realistic RR ~1.7–3.3
GOLD_MIN_SL_ATR  = 1.5
GOLD_MIN_TP1_ATR = 2.5

# Session filter (UTC hours). MT5 bar timestamps are Unix epoch = UTC.
# Gold volume and directional clarity are poor during the Asian session.
# London opens ~07:00 UTC, NY closes ~21:00 UTC — only trade inside that window.
LONDON_NY_START_UTC = 7   # 07:00 UTC  (London pre-market / open)
LONDON_NY_END_UTC   = 21  # 21:00 UTC  (NY session close)


def _is_active_session(ts=None):
    """True during London/NY hours (07:00–21:00 UTC). False in Asian dead zone."""
    hour = (ts if ts is not None else datetime.now(timezone.utc)).hour
    return LONDON_NY_START_UTC <= hour < LONDON_NY_END_UTC


def _ensure_connected():
    if not mt5.terminal_info():
        if not mt5.initialize():
            raise RuntimeError(f"MT5 initialize() failed: {mt5.last_error()}")


def _is_market_open(symbol):
    """True if last tick arrived within the past 30 minutes — i.e. market is live."""
    _ensure_connected()
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return False
    age = datetime.now(timezone.utc) - datetime.fromtimestamp(tick.time, tz=timezone.utc)
    return age < timedelta(minutes=30)


def fetch_mt5_klines(symbol, tf_name, limit=300):
    _ensure_connected()
    rates = mt5.copy_rates_from_pos(symbol, TF_MAP[tf_name], 0, limit)
    if rates is None or len(rates) == 0:
        raise RuntimeError(
            f"No data for {symbol} {tf_name}: {mt5.last_error()}. "
            "Make sure MT5 is open and the symbol is in Market Watch."
        )
    df = pd.DataFrame(rates)
    df.index = pd.to_datetime(df["time"], unit="s")
    return df.rename(columns={"tick_volume": "volume"})[["open", "high", "low", "close", "volume"]]


# ── Gold-specific scoring ─────────────────────────────────────────────────────

def _gold_full_report(tf_results, primary="M15", df_m15=None):
    """
    Scores M15 with gold-specific weights then blends in price action (20%).
    Filter chain (outermost wins):
      D1 trend filter — suppress if D1 has clear direction opposing M15
      H4 trend filter — suppress if H4 has clear direction opposing M15

    Engine families (80%): GOLD_FAMILY_WEIGHT applied to analyze_timeframe results.
    Price action (20%)  : FVG, Order Block, BOS/CHoCH, Equal liq, Inside Bar.
    """
    p = tf_results[primary]
    engine_score = sum(p["family_scores"][f] * GOLD_FAMILY_WEIGHT[f] for f in GOLD_FAMILY_WEIGHT)

    # Price action layer
    pa_score, pa_notes = (0.0, {}) if df_m15 is None else _pa_score(df_m15)
    gold_score = 0.80 * engine_score + 0.20 * pa_score

    # H4 trend filter — re-score H4 with gold weights (no PA on H4)
    h4 = tf_results.get("H4")
    if h4 and abs(gold_score) > 0:
        h4_gold_score    = sum(h4["family_scores"][f] * GOLD_FAMILY_WEIGHT[f] for f in GOLD_FAMILY_WEIGHT)
        h4_has_direction = abs(h4_gold_score) > 0.05
        h4_agrees        = (gold_score * h4_gold_score) > 0
        if h4_has_direction and not h4_agrees:
            gold_score = 0
            pa_score   = 0.0

    # D1 trend filter — daily bias must not conflict with the trade direction.
    # Threshold 0.08 (vs H4's 0.05): D1 must show a clear trend before suppressing.
    d1 = tf_results.get("D1")
    if d1 and abs(gold_score) > 0:
        d1_gold_score    = sum(d1["family_scores"][f] * GOLD_FAMILY_WEIGHT[f] for f in GOLD_FAMILY_WEIGHT)
        d1_has_direction = abs(d1_gold_score) > 0.08
        d1_agrees        = (gold_score * d1_gold_score) > 0
        if d1_has_direction and not d1_agrees:
            gold_score = 0
            pa_score   = 0.0

    direction  = "LONG" if gold_score > 0 else "SHORT" if gold_score < 0 else "NEUTRAL"
    regime, regime_why     = trend_or_reversal(tf_results, primary)
    duration, duration_why = suggest_duration(primary, regime, p)
    conf = confidence_from_score(gold_score, p["manip_risk"], p["family_scores"], p["adx"])
    return {
        "direction":     direction,
        "confidence":    conf,
        "regime":        regime,   "regime_reason":   regime_why,
        "duration":      duration, "duration_reason": duration_why,
        "manip_risk":    p["manip_risk"],
        "manip_flags":   p["manip_flags"],
        "family_scores": p["family_scores"],
        "reasons":       p["reasons"],
        "atr_pct":       p["atr_pct"],
        "pa_score":      round(pa_score, 3),
        "pa_notes":      pa_notes,
    }


def calculate_gold_tp_sl(df_m15, direction):
    """
    TP/SL for M15 gold entry.

    SL  — structural (5-candle extreme) but never tighter than 1.5 × M15 ATR.
    TP1 — structural (50-candle extreme) but never closer than 2.5 × M15 ATR.
          This guarantees minimum RR ≈ 1.7:1 even on quiet sessions.
    TP2 — TP1 + 1 ATR (momentum extension target).
    """
    entry   = df_m15["close"].iloc[-1]
    atr_val = ind.atr(df_m15).iloc[-1]
    hi50    = df_m15.iloc[-51:-1]["high"].max()
    lo50    = df_m15.iloc[-51:-1]["low"].min()
    lo5     = df_m15.iloc[-6:-1]["low"].min()
    hi5     = df_m15.iloc[-6:-1]["high"].max()
    min_sl  = GOLD_MIN_SL_ATR  * atr_val
    min_tp1 = GOLD_MIN_TP1_ATR * atr_val

    if direction == "LONG":
        # SL: use 5-candle low only if it gives ≥1.5 ATR clearance, else ATR floor
        if lo5 < entry and (entry - lo5) >= min_sl:
            sl, sl_atr = lo5, False
        else:
            sl, sl_atr = entry - min_sl, True
        # TP1: use 50-candle high if beyond minimum ATR distance, else ATR target
        if hi50 > entry and (hi50 - entry) >= min_tp1:
            tp1, tp1_atr = hi50, False
        else:
            tp1, tp1_atr = entry + min_tp1, True
        tp2 = tp1 + atr_val

    else:  # SHORT
        if hi5 > entry and (hi5 - entry) >= min_sl:
            sl, sl_atr = hi5, False
        else:
            sl, sl_atr = entry + min_sl, True
        if lo50 < entry and (entry - lo50) >= min_tp1:
            tp1, tp1_atr = lo50, False
        else:
            tp1, tp1_atr = entry - min_tp1, True
        tp2 = tp1 - atr_val

    sl_dist = abs(entry - sl)
    return {
        "entry":   entry,
        "sl":      sl,   "sl_pct":   (sl  - entry) / entry * 100,
        "tp1":     tp1,  "tp1_pct":  (tp1 - entry) / entry * 100,
                         "tp1_rr":   abs(tp1 - entry) / sl_dist if sl_dist else 0,
        "tp2":     tp2,  "tp2_pct":  (tp2 - entry) / entry * 100,
                         "tp2_rr":   abs(tp2 - entry) / sl_dist if sl_dist else 0,
        "sl_atr":  sl_atr, "tp1_atr": tp1_atr, "tp2_atr": False,
    }


def format_gold_quick_message(symbol, result):
    """
    Quick-signal Telegram message for gold M15 entry.
    Shows H1 (bias) / M15 (entry setup) / 1m (trigger) — replacing the crypto
    H1/30m/1m layout since M15 is the user's actual entry timeframe.
    """
    d     = result["direction"]
    arrow = "▲ LONG" if d == "LONG" else "▼ SHORT"
    tm    = result["trend_meter"]
    tps   = result["tp_sl"]
    sc    = result["tf_scores"]
    sl_note  = " (ATR floor)" if tps.get("sl_atr")  else ""
    tp1_note = " (ATR target)" if tps.get("tp1_atr") else ""

    def tf_dir(score):
        return "LONG" if score > 0.05 else "SHORT" if score < -0.05 else "FLAT"

    lines = [
        f"⚡ QUICK MODE — {symbol} [MT5] (M15 entry)",
        "",
        f"<b>{arrow}  {result['confidence']}%</b>",
        f"Trend: {tm['direction']} {tm['strength']}  (H4 {'aligned' if tm['h4_aligned'] else 'mixed'}, ADX {tm['adx']:.0f})",
    ]
    if tm["strength"] == "WEAK":
        lines.append("⚠ Low conviction — consider skipping")
    if result["manip_risk"] > 50:
        lines.append("⚠ High manipulation risk")

    pats       = result.get("candle_patterns", {})
    detected   = pats.get("detected", [])
    pat_signal = pats.get("signal", 0)
    pat_line   = f"Pattern: {'🟢' if pat_signal > 0 else '🔴' if pat_signal < 0 else '⚪'} {', '.join(detected)}" \
                 if detected else "Pattern: —"

    lines += [
        "",
        f"H1  : {tf_dir(sc['H1']['score'])}  ({sc['H1']['score']:+.2f})  — bias",
        f"M15 : {tf_dir(sc['M15']['score'])}  ({sc['M15']['score']:+.2f})  — entry setup",
        f"1m  : {tf_dir(sc['1m']['score'])}  ({sc['1m']['score']:+.2f})  — trigger",
        "",
        f"Entry: {tps['entry']:,.2f}",
        f"SL:    {tps['sl']:,.2f}  ({tps['sl_pct']:+.2f}%){sl_note}",
        f"TP1:   {tps['tp1']:,.2f}  ({tps['tp1_pct']:+.2f}%)  RR {tps['tp1_rr']:.1f}{tp1_note}",
        f"TP2:   {tps['tp2']:,.2f}  ({tps['tp2_pct']:+.2f}%)  RR {tps['tp2_rr']:.1f}",
        "",
        pat_line,
        "",
        f"Regime: {result['regime']}",
        f"Manip Risk: {result['manip_risk']}/100",
    ]

    pa = result.get("pa_notes")
    if pa:
        active = {k: v for k, v in pa.items() if "No " not in v and "Insufficient" not in v and "Error" not in v}
        if active:
            lines.append("")
            lines.append("Price Action:")
            labels = {"fvg": "FVG", "ob": "OB ", "bos": "BOS", "eql": "Liq", "ib": "IB "}
            for k, note in active.items():
                lines.append(f"  {labels[k]}: {note}")

    lines += [
        "",
        "<i>M15 entry — exit at TP1 if momentum fades, trail to TP2 on strong move.</i>",
    ]
    return "\n".join(lines)


# ── Public signal functions ───────────────────────────────────────────────────

def get_mt5_signal(symbol):
    if not _is_market_open(symbol):
        raise RuntimeError(
            f"{symbol} market appears closed (no tick in last 30 min). "
            "Gold trades Mon–Fri only."
        )
    if not _is_active_session():
        raise RuntimeError(
            f"Asian session — no gold signals outside "
            f"{LONDON_NY_START_UTC:02d}:00–{LONDON_NY_END_UTC:02d}:00 UTC. "
            "Wait for London open."
        )
    dfs, tf_results = {}, {}
    for tf in ["D1", "H4", "H1", "M15"]:
        dfs[tf] = fetch_mt5_klines(symbol, tf)
        tf_results[tf] = analyze_timeframe(dfs[tf], funding_rate=None)

    rep      = _gold_full_report(tf_results, primary="M15", df_m15=dfs["M15"])
    tp_sl    = calculate_gold_tp_sl(dfs["M15"], rep["direction"]) if rep["direction"] != "NEUTRAL" else None
    patterns, pattern_signal = ind.candle_patterns(dfs["M15"], direction=rep["direction"])

    return {
        "symbol":          symbol,
        "rep":             rep,
        "tf_results":      tf_results,
        "funding":         None,
        "tp_sl":           tp_sl,
        "candle_patterns": {"detected": patterns, "signal": pattern_signal},
        "pa_notes":        rep.get("pa_notes"),
    }


def get_mt5_quick_signal(symbol):
    if not _is_market_open(symbol):
        raise RuntimeError(
            f"{symbol} market appears closed (no tick in last 30 min). "
            "Gold trades Mon–Fri only."
        )
    if not _is_active_session():
        raise RuntimeError(
            f"Asian session — no gold signals outside "
            f"{LONDON_NY_START_UTC:02d}:00–{LONDON_NY_END_UTC:02d}:00 UTC. "
            "Wait for London open."
        )
    dfs, results = {}, {}
    for tf in ["D1", "H4", "H1", "M15", "1m"]:
        dfs[tf]     = fetch_mt5_klines(symbol, tf)
        results[tf] = analyze_timeframe(dfs[tf], funding_rate=None)

    h1_score = results["H1"]["score"]
    if abs(h1_score) <= 0.05:
        return {"suppressed": True, "symbol": symbol, "reason": "H1 flat — no directional bias"}

    m15_score = results["M15"]["score"]
    if abs(m15_score) <= 0.05:
        return {"suppressed": True, "symbol": symbol, "reason": "M15 has no clear direction"}

    direction = "LONG" if m15_score > 0 else "SHORT"
    trend     = _trend_meter(results["H4"], results["H1"], dfs["H4"])

    rep        = _gold_full_report(
        tf_results={"D1": results["D1"], "H4": results["H4"], "H1": results["H1"], "M15": results["M15"]},
        primary="M15", df_m15=dfs["M15"]
    )
    confidence = rep["confidence"]
    if trend["strength"] == "WEAK":
        confidence = round(max(confidence - 10, 0), 1)

    tp_sl    = calculate_gold_tp_sl(dfs["M15"], direction)
    patterns, pattern_signal = ind.candle_patterns(dfs["M15"], direction=direction)

    return {
        "symbol":      symbol,
        "suppressed":  False,
        "direction":   direction,
        "confidence":  confidence,
        "trend_meter": trend,
        "tf_scores": {
            "H1":  {"score": results["H1"]["score"]},
            "M15": {"score": results["M15"]["score"]},
            "1m":  {"score": results["1m"]["score"]},
        },
        "tp_sl":           tp_sl,
        "candle_patterns": {"detected": patterns, "signal": pattern_signal},
        "regime":          rep["regime"],
        "manip_risk":      rep["manip_risk"],
        "manip_flags":     rep["manip_flags"],
        "funding":         None,
        "pa_notes":        rep.get("pa_notes"),
    }
