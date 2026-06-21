import indicators as ind
from run import fetch_klines, fetch_funding
from engine import analyze_timeframe, full_report

QTF_MAP = {"H4": "4h", "H1": "1h", "30m": "30m", "1m": "1m"}


def calculate_tp_sl(df_1m, direction):
    entry = df_1m["close"].iloc[-1]
    highs, lows = ind.fractal_levels(df_1m)
    sup, res, _, _ = ind.nearest_sr(df_1m)
    atr_val = ind.atr(df_1m).iloc[-1]
    atr_fallback = False

    if direction == "LONG":
        sl = sup if sup else entry - atr_val
        if not sup:
            atr_fallback = True
        sl_dist = entry - sl
        min_tp1 = entry + 1.5 * sl_dist
        res_above = sorted(x for x in highs if x > entry)
        tp1_struct = res_above[0] if res_above else None
        if tp1_struct and tp1_struct >= min_tp1:
            tp1 = tp1_struct
        else:
            tp1 = min_tp1
            atr_fallback = True
        tp2_cands = [x for x in highs if x > tp1]
        tp2 = min(tp2_cands) if tp2_cands else tp1 + sl_dist
        tp1_rr = (tp1 - entry) / sl_dist
        tp2_rr = (tp2 - entry) / sl_dist
        sl_pct  = (sl  - entry) / entry * 100
        tp1_pct = (tp1 - entry) / entry * 100
        tp2_pct = (tp2 - entry) / entry * 100
    else:  # SHORT
        sl = res if res else entry + atr_val
        if not res:
            atr_fallback = True
        sl_dist = sl - entry
        min_tp1 = entry - 1.5 * sl_dist
        sup_below = sorted((x for x in lows if x < entry), reverse=True)
        tp1_struct = sup_below[0] if sup_below else None
        if tp1_struct and tp1_struct <= min_tp1:
            tp1 = tp1_struct
        else:
            tp1 = min_tp1
            atr_fallback = True
        tp2_cands = [x for x in lows if x < tp1]
        tp2 = max(tp2_cands) if tp2_cands else tp1 - sl_dist
        tp1_rr = (entry - tp1) / sl_dist
        tp2_rr = (entry - tp2) / sl_dist
        sl_pct  = (sl  - entry) / entry * 100
        tp1_pct = (tp1 - entry) / entry * 100
        tp2_pct = (tp2 - entry) / entry * 100

    return {
        "entry":       entry,
        "sl":          sl,
        "sl_pct":      sl_pct,
        "tp1":         tp1,
        "tp1_pct":     tp1_pct,
        "tp1_rr":      round(tp1_rr, 1),
        "tp2":         tp2,
        "tp2_pct":     tp2_pct,
        "tp2_rr":      round(tp2_rr, 1),
        "atr_fallback": atr_fallback,
    }
