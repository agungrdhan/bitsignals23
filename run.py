import requests
import pandas as pd
from engine import analyze_timeframe, full_report

FAPI = "https://fapi.binance.com"
TF_MAP = {"H4": "4h", "H1": "1h", "M15": "15m"}


def fetch_klines(symbol, interval, limit=300):
    url = f"{FAPI}/fapi/v1/klines"
    r = requests.get(url, params={"symbol": symbol, "interval": interval, "limit": limit}, timeout=10)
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
        r = requests.get(f"{FAPI}/fapi/v1/premiumIndex", params={"symbol": symbol}, timeout=10)
        return float(r.json()["lastFundingRate"]) * 100
    except Exception:
        return None


def get_signal(symbol):
    funding = fetch_funding(symbol)
    tf_results = {}
    for tf, interval in TF_MAP.items():
        df = fetch_klines(symbol, interval)
        tf_results[tf] = analyze_timeframe(df, funding_rate=funding)
    rep = full_report(tf_results, primary="H1", funding_rate=funding)
    return {"symbol": symbol, "rep": rep, "tf_results": tf_results, "funding": funding}


def format_telegram_message(symbol, rep, tf_results, funding, prefix=""):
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
        f"Hold: {rep['duration']}",
        f"Manip Risk: {rep['manip_risk']}/100",
    ]
    if rep["manip_flags"]:
        for _, msg in rep["manip_flags"]:
            lines.append(f"⚠ {msg}")
    lines += ["", "Timeframes:"]
    for tf in ["H4", "H1", "M15"]:
        s = tf_results[tf]["score"]
        d = "LONG" if s > 0.05 else "SHORT" if s < -0.05 else "FLAT"
        lines.append(f"  {tf}: {d} ({s:+.2f})")
    lines += ["", "<i>Not financial advice. Always use a stop.</i>"]
    return "\n".join(lines)
