"""
backtest_xauusd.py
Walk-forward backtest for XAUUSDm using the exact same Python signal engine.
Fetches historical data from the live MT5 terminal, then replays bar-by-bar.

Methodology:
- At each evaluation bar, slice the prior 300 candles per TF and run the engine
- Signal fires if confidence >= MIN_CONF and direction != NEUTRAL
- Walk forward bar-by-bar to see if TP1 or SL is hit first (max 96 bars = 24h)
- One trade at a time: skip ahead after each trade resolves
- Timeouts (neither hit within 24h) are reported separately and excluded from win rate
"""
import MetaTrader5 as mt5
import pandas as pd
from mt5_data import (_gold_full_report, calculate_gold_tp_sl, _ensure_connected,
                      TF_MAP, _is_active_session)
from engine import analyze_timeframe

SYMBOL          = "XAUUSDm"
WARMUP          = 300    # bars needed to warm up indicators before first signal
MIN_CONF        = 60     # minimum confidence for SHORT signals
MIN_CONF_LONG   = 70     # stricter bar for LONG signals (counter-trend risk when D1 bearish)
MAX_BARS_FWD    = 96     # max 96 M15 bars (24h) to find TP/SL before timeout
FETCH_LIMIT     = 3000   # ~6 months of M15 bars
FETCH_LIMIT_D1  = 500    # ~2 years of D1 bars (indicators need 200+ bars)
EVAL_EVERY      = 4      # check for signal every N M15 bars (4 = every H1 close)


def fetch_all(symbol, tf_name, limit):
    _ensure_connected()
    rates = mt5.copy_rates_from_pos(symbol, TF_MAP[tf_name], 0, limit)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"Could not fetch {symbol} {tf_name}")
    df = pd.DataFrame(rates)
    df.index = pd.to_datetime(df["time"], unit="s")
    return df.rename(columns={"tick_volume": "volume"})[["open", "high", "low", "close", "volume"]]


def run_backtest():
    print(f"Fetching {SYMBOL} historical data from MT5...")
    m15_all = fetch_all(SYMBOL, "M15", FETCH_LIMIT)
    h1_all  = fetch_all(SYMBOL, "H1",  FETCH_LIMIT)
    h4_all  = fetch_all(SYMBOL, "H4",  FETCH_LIMIT)
    d1_all  = fetch_all(SYMBOL, "D1",  FETCH_LIMIT_D1)

    start_dt = m15_all.index[0].strftime("%Y-%m-%d")
    end_dt   = m15_all.index[-1].strftime("%Y-%m-%d")
    print(f"M15 bars: {len(m15_all)}  |  Period: {start_dt} to {end_dt}")
    print(f"Min confidence: {MIN_CONF}%  |  Max hold: {MAX_BARS_FWD} bars (24h)")
    print("-" * 65)

    trades = []
    i = WARMUP

    while i < len(m15_all) - MAX_BARS_FWD - 1:
        current_time = m15_all.index[i]

        # Slice each TF up to (and including) the current bar
        m15 = m15_all.iloc[max(0, i - 299): i + 1]
        h1  = h1_all[h1_all.index <= current_time].iloc[-300:]
        h4  = h4_all[h4_all.index <= current_time].iloc[-300:]
        d1  = d1_all[d1_all.index <= current_time].iloc[-300:]

        if len(m15) < 100 or len(h1) < 30 or len(h4) < 10 or len(d1) < 50:
            i += EVAL_EVERY
            continue

        # Skip Asian session — low volume, wide spreads, noisy signals
        if not _is_active_session(current_time):
            i += EVAL_EVERY
            continue

        try:
            tf_results = {
                "D1":  analyze_timeframe(d1,  funding_rate=None),
                "H4":  analyze_timeframe(h4,  funding_rate=None),
                "H1":  analyze_timeframe(h1,  funding_rate=None),
                "M15": analyze_timeframe(m15, funding_rate=None),
            }
            rep = _gold_full_report(tf_results, primary="M15", df_m15=m15)
        except Exception:
            i += EVAL_EVERY
            continue

        conf      = rep["confidence"]
        direction = rep["direction"]

        min_required = MIN_CONF_LONG if direction == "LONG" else MIN_CONF
        if conf < min_required or direction == "NEUTRAL":
            i += EVAL_EVERY
            continue

        # Signal fired — compute TP/SL and walk forward
        tp_sl     = calculate_gold_tp_sl(m15, direction)
        entry     = tp_sl["entry"]
        sl        = tp_sl["sl"]
        tp1       = tp_sl["tp1"]
        tp1_rr    = tp_sl["tp1_rr"]
        outcome   = "TIMEOUT"
        bars_held = MAX_BARS_FWD

        # Breakeven stop: 1× SL distance in our favour → move SL to entry
        sl_dist      = abs(sl - entry)
        be_trigger   = entry - sl_dist if direction == "SHORT" else entry + sl_dist
        at_breakeven = False
        active_sl    = sl

        for j in range(i + 1, min(i + 1 + MAX_BARS_FWD, len(m15_all))):
            bar = m15_all.iloc[j]
            if direction == "LONG":
                if not at_breakeven and bar["high"] >= be_trigger:
                    at_breakeven = True
                    active_sl    = entry
                if bar["low"] <= active_sl:
                    outcome, bars_held = ("SCRATCH" if at_breakeven else "LOSS"), j - i
                    break
                if bar["high"] >= tp1:
                    outcome, bars_held = "WIN", j - i
                    break
            else:  # SHORT
                if not at_breakeven and bar["low"] <= be_trigger:
                    at_breakeven = True
                    active_sl    = entry
                if bar["high"] >= active_sl:
                    outcome, bars_held = ("SCRATCH" if at_breakeven else "LOSS"), j - i
                    break
                if bar["low"] <= tp1:
                    outcome, bars_held = "WIN", j - i
                    break

        icon = "W" if outcome == "WIN" else "L" if outcome == "LOSS" else "S" if outcome == "SCRATCH" else "T"
        print(f"  {icon} {current_time.strftime('%Y-%m-%d %H:%M')}  {direction:5s}  "
              f"{conf:.0f}%  {outcome:7s}  {bars_held:2d}bars  RR {tp1_rr:.1f}  "
              f"entry={entry:,.2f}  sl={sl:,.2f}  tp={tp1:,.2f}")

        trades.append({
            "time":       current_time,
            "direction":  direction,
            "confidence": conf,
            "entry":      entry,
            "sl":         sl,
            "tp1":        tp1,
            "outcome":    outcome,
            "bars_held":  bars_held,
            "rr":         tp1_rr,
        })

        # Advance past this trade (don't look for new signals while in a trade)
        i += bars_held + EVAL_EVERY

    return trades


if __name__ == "__main__":
    trades = run_backtest()
    print()

    if not trades:
        print("No trades generated — try lowering MIN_CONF or increasing FETCH_LIMIT.")
    else:
        df       = pd.DataFrame(trades)
        wins     = (df["outcome"] == "WIN").sum()
        losses   = (df["outcome"] == "LOSS").sum()
        scratches = (df["outcome"] == "SCRATCH").sum()
        timeouts  = (df["outcome"] == "TIMEOUT").sum()
        decided   = wins + losses  # scratches & timeouts excluded from WR

        win_rate      = wins / decided * 100 if decided else 0
        decided_df    = df[df["outcome"].isin(["WIN", "LOSS"])]
        avg_rr        = decided_df["rr"].mean()
        profit_factor = (wins * avg_rr) / losses if losses > 0 else float("inf")
        avg_hold      = df["bars_held"].mean() * 15  # in minutes
        avg_conf      = df["confidence"].mean()

        longs  = (df["direction"] == "LONG").sum()
        shorts = (df["direction"] == "SHORT").sum()
        long_wr  = (df[(df["direction"] == "LONG")  & (df["outcome"] == "WIN")].shape[0] / longs  * 100) if longs  else 0
        short_wr = (df[(df["direction"] == "SHORT") & (df["outcome"] == "WIN")].shape[0] / shorts * 100) if shorts else 0

        period = f"{df['time'].min().strftime('%Y-%m-%d')} to {df['time'].max().strftime('%Y-%m-%d')}"

        print("=" * 55)
        print(f"  BACKTEST RESULTS  —  {SYMBOL}")
        print(f"  Period : {period}")
        print("=" * 55)
        print(f"  Total signals   : {len(df)}")
        print(f"  Wins            : {wins}")
        print(f"  Losses          : {losses}")
        print(f"  Scratches (BE)  : {scratches}  (excluded from win rate)")
        print(f"  Timeouts (24h)  : {timeouts}  (excluded from win rate)")
        print(f"  Win Rate        : {win_rate:.1f}%")
        print(f"  Avg RR (TP1)    : {avg_rr:.2f}")
        print(f"  Profit Factor   : {profit_factor:.2f}")
        print(f"  Avg Hold        : {avg_hold:.0f} min")
        print(f"  Avg Confidence  : {avg_conf:.1f}%")
        print(f"  LONG  signals   : {longs}  (win rate {long_wr:.1f}%)")
        print(f"  SHORT signals   : {shorts}  (win rate {short_wr:.1f}%)")
        print("=" * 55)
