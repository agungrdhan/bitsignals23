import indicators as ind
from run import fetch_klines, fetch_funding
from engine import analyze_timeframe, full_report

QTF_MAP = {"H4": "4h", "H1": "1h", "30m": "30m", "1m": "1m"}


def calculate_tp_sl(df_1m, direction):
    entry = df_1m["close"].iloc[-1]
    highs, lows = ind.fractal_levels(df_1m)
    sup, res, _, _ = ind.nearest_sr(df_1m)
    atr_val = ind.atr(df_1m).iloc[-1]
    sl_atr = False
    tp1_atr = False
    tp2_atr = False

    if direction == "LONG":
        sl = sup if sup else entry - atr_val
        if not sup:
            sl_atr = True
        sl_dist = entry - sl
        if sl_dist <= 0:
            sl = entry - atr_val
            sl_dist = atr_val
            sl_atr = True
        min_tp1 = entry + 1.5 * sl_dist
        res_above = sorted(x for x in highs if x > entry)
        tp1_struct = res_above[0] if res_above else None
        if tp1_struct and tp1_struct >= min_tp1:
            tp1 = tp1_struct
        else:
            tp1 = min_tp1
            tp1_atr = True
        tp2_cands = [x for x in highs if x > tp1]
        if tp2_cands:
            tp2 = min(tp2_cands)
        else:
            tp2 = tp1 + sl_dist
            tp2_atr = True
        tp1_rr = (tp1 - entry) / sl_dist
        tp2_rr = (tp2 - entry) / sl_dist
        sl_pct  = (sl  - entry) / entry * 100
        tp1_pct = (tp1 - entry) / entry * 100
        tp2_pct = (tp2 - entry) / entry * 100
    else:  # SHORT
        sl = res if res else entry + atr_val
        if not res:
            sl_atr = True
        sl_dist = sl - entry
        if sl_dist <= 0:
            sl = entry + atr_val
            sl_dist = atr_val
            sl_atr = True
        min_tp1 = entry - 1.5 * sl_dist
        sup_below = sorted((x for x in lows if x < entry), reverse=True)
        tp1_struct = sup_below[0] if sup_below else None
        if tp1_struct and tp1_struct <= min_tp1:
            tp1 = tp1_struct
        else:
            tp1 = min_tp1
            tp1_atr = True
        tp2_cands = [x for x in lows if x < tp1]
        if tp2_cands:
            tp2 = max(tp2_cands)
        else:
            tp2 = tp1 - sl_dist
            tp2_atr = True
        tp1_rr = (entry - tp1) / sl_dist
        tp2_rr = (entry - tp2) / sl_dist
        sl_pct  = (sl  - entry) / entry * 100
        tp1_pct = (tp1 - entry) / entry * 100
        tp2_pct = (tp2 - entry) / entry * 100

    return {
        "entry":   entry,
        "sl":      sl,
        "sl_pct":  sl_pct,
        "tp1":     tp1,
        "tp1_pct": tp1_pct,
        "tp1_rr":  tp1_rr,
        "tp2":     tp2,
        "tp2_pct": tp2_pct,
        "tp2_rr":  tp2_rr,
        "sl_atr":  sl_atr,
        "tp1_atr": tp1_atr,
        "tp2_atr": tp2_atr,
    }


def _trend_meter(h4_result, h1_result, df_h4):
    h1_score = h1_result["score"]
    h1_adx   = h1_result["adx"]
    h4_ema, _ = ind.ema_stack(df_h4)
    h4_agrees  = (h4_result["score"] > 0) == (h1_score > 0)
    h4_aligned = (h4_ema != 0) and h4_agrees
    strength   = "STRONG" if (h1_adx >= 25 and h4_aligned) else "WEAK"
    direction  = "▲" if h1_score > 0 else "▼"
    return {"direction": direction, "strength": strength, "adx": h1_adx, "h4_aligned": h4_aligned}


def get_quick_signal(symbol):
    funding = fetch_funding(symbol)
    dfs     = {tf: fetch_klines(symbol, interval) for tf, interval in QTF_MAP.items()}
    results = {tf: analyze_timeframe(dfs[tf], funding_rate=funding) for tf in QTF_MAP}

    h1_score = results["H1"]["score"]
    if abs(h1_score) <= 0.05:
        return {"suppressed": True, "symbol": symbol, "reason": "H1 flat"}

    primary_score = results["30m"]["score"]
    if abs(primary_score) <= 0.05:
        return {"suppressed": True, "symbol": symbol, "reason": "30m has no clear direction"}
    direction = "LONG" if primary_score > 0 else "SHORT"

    trend = _trend_meter(results["H4"], results["H1"], dfs["H4"])

    rep = full_report(
        {"H4": results["H4"], "H1": results["H1"], "M15": results["30m"]},
        primary="M15",
        funding_rate=funding,
    )
    confidence = rep["confidence"]
    if trend["strength"] == "WEAK":
        confidence = round(max(confidence - 10, 0), 1)

    tp_sl = calculate_tp_sl(dfs["1m"], direction)

    return {
        "symbol":      symbol,
        "suppressed":  False,
        "direction":   direction,
        "confidence":  confidence,
        "trend_meter": trend,
        "tf_scores": {
            "H1":  {"score": results["H1"]["score"]},
            "30m": {"score": results["30m"]["score"]},
            "1m":  {"score": results["1m"]["score"]},
        },
        "tp_sl":       tp_sl,
        "regime":      rep["regime"],
        "manip_risk":  rep["manip_risk"],
        "manip_flags": rep["manip_flags"],
        "funding":     funding,
    }


def format_quick_message(symbol, result):
    d     = result["direction"]
    arrow = "▲ LONG" if d == "LONG" else "▼ SHORT"
    tm    = result["trend_meter"]
    tps   = result["tp_sl"]
    sc    = result["tf_scores"]
    sl_note  = " (ATR est.)" if tps.get("sl_atr")  else ""
    tp1_note = " (ATR est.)" if tps.get("tp1_atr") else ""
    tp2_note = " (ATR est.)" if tps.get("tp2_atr") else ""

    def tf_dir(score):
        return "LONG" if score > 0.05 else "SHORT" if score < -0.05 else "FLAT"

    lines = [
        f"⚡ QUICK MODE — {symbol} (10-15 min)",
        "",
        f"<b>{arrow}  {result['confidence']}%</b>",
        f"Trend: {tm['direction']} {tm['strength']}  (H4 {'aligned' if tm['h4_aligned'] else 'mixed'}, ADX {tm['adx']:.0f})",
    ]
    if tm["strength"] == "WEAK":
        lines.append("⚠ Low conviction — consider skipping")
    if result["manip_risk"] > 50:
        lines.append("⚠ High manipulation risk")
    lines += [
        "",
        f"H1  : {tf_dir(sc['H1']['score'])}  ({sc['H1']['score']:+.2f})  — trend context",
        f"30m : {tf_dir(sc['30m']['score'])}  ({sc['30m']['score']:+.2f})  — setup confirmed",
        f"1m  : {tf_dir(sc['1m']['score'])}  ({sc['1m']['score']:+.2f})  — trigger active",
        "",
        f"SL:  {tps['sl']:,.0f}  ({tps['sl_pct']:+.2f}%){sl_note}",
        f"TP1: {tps['tp1']:,.0f}  ({tps['tp1_pct']:+.2f}%)  RR {tps['tp1_rr']:.1f}{tp1_note}",
        f"TP2: {tps['tp2']:,.0f}  ({tps['tp2_pct']:+.2f}%)  RR {tps['tp2_rr']:.1f}{tp2_note}",
        "",
        f"Regime: {result['regime']}",
        f"Manip Risk: {result['manip_risk']}/100",
        "",
        "<i>Quick mode: tight hold 10-15 min. Exit at TP1 if momentum fades.</i>",
    ]
    return "\n".join(lines)
