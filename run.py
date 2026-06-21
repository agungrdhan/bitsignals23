"""
run.py
Data layer (Binance public API, no key needed) + main runner.

Run on your Windows PC:
    pip install requests pandas numpy
    python run.py

For Exness/MT5 instead of Binance, swap fetch_klines() to pull from MetaTrader5
(you already have that wiring from your XAUUSD bot — same DataFrame shape).
"""
import sys
import time
import requests
import pandas as pd
import numpy as np
from engine import analyze_timeframe, full_report

BINANCE = "https://api.binance.com"
SYMBOL = "BTCUSDT"
FAPI = "https://fapi.binance.com"   # futures, for funding rate

TF_MAP = {"H4": "4h", "H1": "1h", "M15": "15m"}

TELEGRAM_TOKEN = "TELEGRAM_TOKEN_REDACTED"
TELEGRAM_CHAT_ID = "1697248403"


def fetch_klines(symbol, interval, limit=300):
    url = f"{BINANCE}/api/v3/klines"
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
        return float(r.json()["lastFundingRate"]) * 100  # to %
    except Exception:
        return None


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"}
    try:
        r = requests.post(url, json=payload, timeout=10)
        r.raise_for_status()
    except Exception as e:
        print(f"Telegram send failed: {e}")


def format_telegram_message(symbol, rep, tf_results, funding):
    arrow = {"LONG": "▲ LONG", "SHORT": "▼ SHORT", "NEUTRAL": "■ NEUTRAL"}[rep["direction"]]
    lines = [
        f"<b>{symbol}  {arrow}  {rep['confidence']}%</b>",
        "",
    ]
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


def bar(score, width=20):
    """Render a -1..1 score as a centered bar."""
    pos = int((score + 1) / 2 * width)
    return "[" + "·" * pos + "|" + "·" * (width - pos) + "]"


def main(symbol=None):
    if symbol is None:
        symbol = sys.argv[1] if len(sys.argv) > 1 else SYMBOL
    print(f"\nFetching {symbol} multi-timeframe data from Binance...\n")
    funding = fetch_funding(symbol)
    tf_results = {}
    for tf, interval in TF_MAP.items():
        df = fetch_klines(symbol, interval)
        tf_results[tf] = analyze_timeframe(df, funding_rate=funding)

    rep = full_report(tf_results, primary="H1", funding_rate=funding)

    arrow = {"LONG": "▲ LONG", "SHORT": "▼ SHORT", "NEUTRAL": "■ NEUTRAL"}[rep["direction"]]
    print("=" * 64)
    print(f"  {symbol}   SIGNAL: {arrow}    CONFIDENCE: {rep['confidence']}%")
    print("=" * 64)
    if funding is not None:
        print(f"  Funding rate: {funding:+.4f}%   |   ATR: {rep['atr_pct']:.2f}% of price")
    print(f"\n  REGIME : {rep['regime']}")
    print(f"           {rep['regime_reason']}")
    print(f"\n  HOLD   : {rep['duration']}")
    print(f"           {rep['duration_reason']}")

    print(f"\n  MANIPULATION RISK: {rep['manip_risk']}/100")
    if rep["manip_flags"]:
        for tag, msg in rep["manip_flags"]:
            print(f"    ⚠ {msg}")
    else:
        print("    none flagged")

    print("\n  FAMILY SCORES (-1 bear .. +1 bull):")
    for fam, sc in rep["family_scores"].items():
        print(f"    {fam:<11} {bar(sc)} {sc:+.2f}")

    print("\n  MULTI-TIMEFRAME DIRECTION:")
    for tf in ["H4", "H1", "M15"]:
        s = tf_results[tf]["score"]
        d = "LONG" if s > 0.05 else "SHORT" if s < -0.05 else "flat"
        print(f"    {tf:<4} {bar(s)} {s:+.2f}  ({d})")

    print("\n  WHY (H1 breakdown):")
    for fam, lines in rep["reasons"].items():
        print(f"    [{fam}]")
        for ln in lines:
            print(f"       - {ln}")

    print("\n" + "=" * 64)
    print("  NOT FINANCIAL ADVICE. Confidence is a model score, not a probability")
    print("  of profit. Always use a stop. Backtest before trusting live.")
    print("=" * 64 + "\n")

    msg = format_telegram_message(symbol, rep, tf_results, funding)
    send_telegram(msg)
    print("Signal sent to Telegram.")


if __name__ == "__main__":
    symbol = sys.argv[1] if len(sys.argv) > 1 else SYMBOL
    print(f"Starting hourly signal loop for {symbol}. Press Ctrl+C to stop.\n")
    while True:
        try:
            main(symbol)
        except Exception as e:
            print(f"Error during run: {e}")
        print("Sleeping 1 hour...\n")
        time.sleep(3600)
