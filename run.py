import html
import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
import pandas as pd
import indicators as ind
from engine import analyze_timeframe, full_report

FAPI = "https://fapi.binance.com"
TF_MAP = {"H4": "4h", "H1": "1h", "M15": "15m"}


def fetch_klines(symbol, interval, limit=300):
    url = f"{FAPI}/fapi/v1/klines"
    r = requests.get(url, params={"symbol": symbol, "interval": interval, "limit": limit}, timeout=10, verify=False)
    r.raise_for_status()
    cols = ["open_time", "open", "high", "low", "close", "volume", "close_time",
            "qav", "trades", "tbbav", "tbqav", "ignore"]
    df = pd.DataFrame(r.json(), columns=cols)
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = df[c].astype(float)
    df.index = pd.to_datetime(df["open_time"], unit="ms")
    return df[["open", "high", "low", "close", "volume"]]


def fetch_funding(symbol):
    try:
        r = requests.get(f"{FAPI}/fapi/v1/premiumIndex", params={"symbol": symbol}, timeout=10, verify=False)
        return float(r.json()["lastFundingRate"]) * 100
    except Exception:
        return None


def get_signal(symbol):
    from quick_engine import calculate_tp_sl
    funding = fetch_funding(symbol)
    dfs = {}
    tf_results = {}
    for tf, interval in TF_MAP.items():
        df = fetch_klines(symbol, interval)
        dfs[tf] = df
        tf_results[tf] = analyze_timeframe(df, funding_rate=funding)
    rep = full_report(tf_results, primary="H1", funding_rate=funding)
    tp_sl = calculate_tp_sl(dfs["M15"], rep["direction"]) if rep["direction"] != "NEUTRAL" else None
    patterns, pattern_signal = ind.candle_patterns(dfs["M15"], direction=rep["direction"])
    return {
        "symbol": symbol, "rep": rep, "tf_results": tf_results, "funding": funding,
        "tp_sl": tp_sl,
        "candle_patterns": {"detected": patterns, "signal": pattern_signal},
    }


def format_telegram_message(symbol, rep, tf_results, funding, prefix="", tp_sl=None, candle_patterns=None, pa_notes=None):
    arrow = {"LONG": "▲ LONG", "SHORT": "▼ SHORT", "NEUTRAL": "■ NEUTRAL"}[rep["direction"]]
    lines = []
    if prefix:
        lines.append(prefix)
        lines.append("")
    lines += [f"<b>{symbol}  {arrow}  {rep['confidence']}%</b>", ""]
    if funding is not None:
        lines.append(f"Funding: {funding:+.4f}%  |  ATR: {rep['atr_pct']:.2f}%")
    lines += [
        f"Regime: <b>{rep['regime']}</b>",
        f"Hold: {html.escape(rep['duration'])}",
        f"Manip Risk: {rep['manip_risk']}/100",
    ]
    if rep["manip_flags"]:
        for _, msg in rep["manip_flags"]:
            lines.append(f"⚠ {html.escape(msg)}")
    lines += ["", "Timeframes:"]
    for tf in ["H4", "H1", "M15"]:
        s = tf_results[tf]["score"]
        d = "LONG" if s > 0.05 else "SHORT" if s < -0.05 else "FLAT"
        lines.append(f"  {tf}: {d} ({s:+.2f})")
    if tp_sl:
        tps = tp_sl
        sl_note  = " (ATR est.)" if tps.get("sl_atr")  else ""
        tp1_note = " (ATR est.)" if tps.get("tp1_atr") else ""
        tp2_note = " (ATR est.)" if tps.get("tp2_atr") else ""
        lines += [
            "",
            f"Entry: {tps['entry']:,.2f}",
            f"SL:    {tps['sl']:,.2f}  ({tps['sl_pct']:+.2f}%){sl_note}",
            f"TP1:   {tps['tp1']:,.2f}  ({tps['tp1_pct']:+.2f}%)  RR {tps['tp1_rr']:.1f}{tp1_note}",
            f"TP2:   {tps['tp2']:,.2f}  ({tps['tp2_pct']:+.2f}%)  RR {tps['tp2_rr']:.1f}{tp2_note}",
        ]
    if candle_patterns is not None:
        detected = candle_patterns.get("detected", [])
        pat_signal = candle_patterns.get("signal", 0)
        if detected:
            pat_icon = "🟢" if pat_signal > 0 else ("🔴" if pat_signal < 0 else "⚪")
            pat_line = f"Pattern: {pat_icon} {', '.join(detected)}"
        else:
            pat_line = "Pattern: —"
        lines += ["", pat_line]
    if pa_notes:
        active = {k: v for k, v in pa_notes.items() if "No " not in v and "Insufficient" not in v and "Error" not in v}
        if active:
            lines.append("")
            lines.append("Price Action:")
            labels = {"fvg": "FVG", "ob": "OB ", "bos": "BOS", "eql": "Liq", "ib": "IB "}
            for k, note in active.items():
                lines.append(f"  {labels.get(k, k)}: {note}")
    lines += ["", "<i>Not financial advice. Always use a stop.</i>"]
    return "\n".join(lines)
