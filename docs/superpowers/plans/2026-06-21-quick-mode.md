# Quick Mode Signal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `/signal_quick` Telegram command delivering a 10–15 min scalp signal with trend meter (STRONG/WEAK), structure-based TP1/TP2/SL (TP1 always ≥ 1.5 RR), and a concise action-focused message.

**Architecture:** New `quick_engine.py` owns all quick-mode logic: TP/SL calculation, signal assembly, trend meter, and message formatting. `bot.py` gets one new command handler. Nothing else changes.

**Tech Stack:** requests, pandas, numpy (all existing — no new dependencies)

> **Telegram note:** Command names only support letters, digits, and underscores. The command is registered as `/signal_quick` (underscore), not `/signal-quick` (hyphen). Users type `/signal_quick` in Telegram.

## Global Constraints

- All market data from Binance futures only: `https://fapi.binance.com/fapi/v1/klines`
- Timeframes: H4=`4h` (trend meter only), H1=`1h` (trend context), 30m=`30m` (setup/primary), 1m=`1m` (trigger + TP/SL source)
- `engine.py`, `indicators.py`, `manipulation.py`, `run.py` — do NOT modify
- TP1 RR must always be ≥ 1.5 by construction
- Entry price = `df_1m["close"].iloc[-1]`
- If H1 score within ±0.05 (flat): suppress signal, reply `No clear direction on H1 — skipping quick signal.`
- If 30m score within ±0.05 (flat): suppress signal, reply `No clear direction on 30m — skipping quick signal.`
- HTML parse mode for all Telegram messages

---

## File Map

| File | Action | Responsibility |
|---|---|---|
| `quick_engine.py` | Create | `calculate_tp_sl()`, `_trend_meter()`, `get_quick_signal()`, `format_quick_message()` |
| `bot.py` | Modify | Add `cmd_signal_quick`, import from `quick_engine`, register `/signal_quick` |
| `tests/test_quick_engine.py` | Create | Unit tests for `calculate_tp_sl` and `format_quick_message` |

---

### Task 1: `calculate_tp_sl()` — structure-based TP/SL with 1.5 RR floor

**Files:**
- Create: `quick_engine.py` (partial — `calculate_tp_sl` only)
- Create: `tests/test_quick_engine.py`

**Interfaces:**
- Produces: `calculate_tp_sl(df_1m: pd.DataFrame, direction: str) -> dict`
  - Keys: `entry: float`, `sl: float`, `sl_pct: float`, `tp1: float`, `tp1_pct: float`, `tp1_rr: float`, `tp2: float`, `tp2_pct: float`, `tp2_rr: float`, `atr_fallback: bool`

- [ ] **Step 1: Install pytest**

```bash
pip3 install pytest
```

Expected: `Successfully installed pytest-...` or `Requirement already satisfied`

- [ ] **Step 2: Create `tests/test_quick_engine.py` with failing tests**

Create `/Users/agungrdhan/Projects/bitsignals/tests/test_quick_engine.py`:

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pandas as pd
import numpy as np
import pytest


def make_df(n=60):
    """Synthetic 1m OHLCV with clear fractal highs/lows for S/R detection."""
    base = 64000.0
    pattern = (
        [base - 200] * 5 +
        [base - 150] * 5 +
        [base - 100] * 5 +
        [base] * 5 +
        [base + 150] * 5 +
        [base + 100] * 5 +
        [base + 50] * 5 +
        [base] * 5 +
        [base - 80] * 5 +
        [base - 50] * 5 +
        [base] * 5 +
        [base + 200] * 5
    )
    closes = pattern[:n]
    df = pd.DataFrame({
        "open":   [c - 10 for c in closes],
        "high":   [c + 30 for c in closes],
        "low":    [c - 30 for c in closes],
        "close":  closes,
        "volume": [1000.0] * n,
    })
    df.index = pd.date_range("2024-01-01", periods=n, freq="1min")
    return df


# --- calculate_tp_sl tests ---

from quick_engine import calculate_tp_sl


def test_long_tp1_rr_at_least_1_5():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["tp1_rr"] >= 1.5, f"TP1 RR {result['tp1_rr']} is below 1.5"


def test_long_sl_below_entry():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["sl"] < result["entry"]


def test_long_tp1_above_entry():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["tp1"] > result["entry"]


def test_long_tp2_above_tp1():
    result = calculate_tp_sl(make_df(), "LONG")
    assert result["tp2"] > result["tp1"]


def test_short_tp1_rr_at_least_1_5():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["tp1_rr"] >= 1.5, f"TP1 RR {result['tp1_rr']} is below 1.5"


def test_short_sl_above_entry():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["sl"] > result["entry"]


def test_short_tp1_below_entry():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["tp1"] < result["entry"]


def test_short_tp2_below_tp1():
    result = calculate_tp_sl(make_df(), "SHORT")
    assert result["tp2"] < result["tp1"]
```

- [ ] **Step 3: Run tests — verify they fail**

```bash
cd /Users/agungrdhan/Projects/bitsignals && python3 -m pytest tests/test_quick_engine.py -v 2>&1 | head -15
```

Expected: `ModuleNotFoundError: No module named 'quick_engine'`

- [ ] **Step 4: Create `quick_engine.py` with `calculate_tp_sl`**

Create `/Users/agungrdhan/Projects/bitsignals/quick_engine.py`:

```python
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
```

- [ ] **Step 5: Run tests — verify they pass**

```bash
cd /Users/agungrdhan/Projects/bitsignals && python3 -m pytest tests/test_quick_engine.py -v
```

Expected: 8 tests PASS, 0 failures.

- [ ] **Step 6: Commit**

```bash
git add quick_engine.py tests/test_quick_engine.py && git commit -m "feat: quick_engine calculate_tp_sl with 1.5 RR minimum enforcement"
```

---

### Task 2: Signal assembly, trend meter, and message formatter

**Files:**
- Modify: `quick_engine.py` (add `_trend_meter`, `get_quick_signal`, `format_quick_message`)
- Modify: `tests/test_quick_engine.py` (add formatter tests)

**Interfaces:**
- Consumes: `calculate_tp_sl(df_1m, direction) -> dict` from Task 1
- Produces:
  - `get_quick_signal(symbol: str) -> dict` — keys: `symbol`, `suppressed`, `reason` (if suppressed), `direction`, `confidence`, `trend_meter`, `tf_scores`, `tp_sl`, `regime`, `manip_risk`, `manip_flags`, `funding`
  - `format_quick_message(symbol: str, result: dict) -> str`
  - `trend_meter` dict keys: `direction: str` (`"▲"` or `"▼"`), `strength: str` (`"STRONG"` or `"WEAK"`), `adx: float`, `h4_aligned: bool`
  - `tf_scores` dict keys: `"H1"`, `"30m"`, `"1m"` — each `{"score": float}`

- [ ] **Step 1: Add formatter tests to `tests/test_quick_engine.py`**

Append to the bottom of `tests/test_quick_engine.py`:

```python
# --- format_quick_message tests ---

from quick_engine import format_quick_message


def _make_result(direction="LONG", strength="STRONG", manip_risk=15, atr_fallback=False):
    entry = 64000.0
    sl    = 63820.0
    tp1   = 64270.0
    tp2   = 64540.0
    sl_dist = entry - sl
    return {
        "symbol":     "BTCUSDT",
        "suppressed": False,
        "direction":  direction,
        "confidence": 72.0,
        "trend_meter": {
            "direction":  "▲" if direction == "LONG" else "▼",
            "strength":   strength,
            "adx":        31.0,
            "h4_aligned": True,
        },
        "tf_scores": {
            "H1":  {"score": 0.82},
            "30m": {"score": 0.61},
            "1m":  {"score": 0.34},
        },
        "tp_sl": {
            "entry":       entry,
            "sl":          sl,
            "sl_pct":      (sl  - entry) / entry * 100,
            "tp1":         tp1,
            "tp1_pct":     (tp1 - entry) / entry * 100,
            "tp1_rr":      round((tp1 - entry) / sl_dist, 1),
            "tp2":         tp2,
            "tp2_pct":     (tp2 - entry) / entry * 100,
            "tp2_rr":      round((tp2 - entry) / sl_dist, 1),
            "atr_fallback": atr_fallback,
        },
        "regime":      "FOLLOW TREND",
        "manip_risk":  manip_risk,
        "manip_flags": [],
        "funding":     0.0047,
    }


def test_message_contains_symbol():
    assert "BTCUSDT" in format_quick_message("BTCUSDT", _make_result())


def test_message_contains_long():
    assert "LONG" in format_quick_message("BTCUSDT", _make_result("LONG"))


def test_message_contains_short():
    assert "SHORT" in format_quick_message("BTCUSDT", _make_result("SHORT"))


def test_message_contains_sl_tp1_tp2():
    msg = format_quick_message("BTCUSDT", _make_result())
    assert "SL" in msg and "TP1" in msg and "TP2" in msg


def test_message_weak_trend_shows_warning():
    assert "Low conviction" in format_quick_message("BTCUSDT", _make_result(strength="WEAK"))


def test_message_high_manip_risk_shows_warning():
    assert "manipulation risk" in format_quick_message("BTCUSDT", _make_result(manip_risk=60))


def test_message_atr_fallback_labeled():
    assert "ATR est." in format_quick_message("BTCUSDT", _make_result(atr_fallback=True))


def test_message_no_atr_label_when_not_fallback():
    assert "ATR est." not in format_quick_message("BTCUSDT", _make_result(atr_fallback=False))
```

- [ ] **Step 2: Run new tests — verify they fail**

```bash
cd /Users/agungrdhan/Projects/bitsignals && python3 -m pytest tests/test_quick_engine.py::test_message_contains_symbol -v
```

Expected: `ImportError` — `format_quick_message` not yet defined

- [ ] **Step 3: Append `_trend_meter`, `get_quick_signal`, and `format_quick_message` to `quick_engine.py`**

Append to the bottom of `/Users/agungrdhan/Projects/bitsignals/quick_engine.py`:

```python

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
        primary="H1",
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
    fallback = " (ATR est.)" if tps["atr_fallback"] else ""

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
        f"SL:  {tps['sl']:,.0f}  ({tps['sl_pct']:+.2f}%){fallback}",
        f"TP1: {tps['tp1']:,.0f}  ({tps['tp1_pct']:+.2f}%)  RR {tps['tp1_rr']}{fallback}",
        f"TP2: {tps['tp2']:,.0f}  ({tps['tp2_pct']:+.2f}%)  RR {tps['tp2_rr']}{fallback}",
        "",
        f"Regime: {result['regime']}",
        f"Manip Risk: {result['manip_risk']}/100",
        "",
        "<i>Quick mode: tight hold 10-15 min. Exit at TP1 if momentum fades.</i>",
    ]
    return "\n".join(lines)
```

- [ ] **Step 4: Run all tests**

```bash
cd /Users/agungrdhan/Projects/bitsignals && python3 -m pytest tests/test_quick_engine.py -v
```

Expected: all 16 tests PASS, 0 failures.

- [ ] **Step 5: Smoke-test with live Binance data**

```bash
python3 -c "
from quick_engine import get_quick_signal, format_quick_message
r = get_quick_signal('BTCUSDT')
if r['suppressed']:
    print('Suppressed:', r.get('reason'))
else:
    print(format_quick_message(r['symbol'], r))
"
```

Expected: prints a formatted quick-mode signal or suppression message with no errors.

- [ ] **Step 6: Commit**

```bash
git add quick_engine.py tests/test_quick_engine.py && git commit -m "feat: quick_engine signal assembly, trend meter, and message formatter"
```

---

### Task 3: `/signal_quick` Telegram command

**Files:**
- Modify: `bot.py`

**Interfaces:**
- Consumes:
  - `get_quick_signal(symbol: str) -> dict` from `quick_engine.py`
  - `format_quick_message(symbol: str, result: dict) -> str` from `quick_engine.py`
- `result["suppressed"]` is `True` when H1 or 30m is flat — handler must check this before sending

- [ ] **Step 1: Add import to `bot.py`**

In `/Users/agungrdhan/Projects/bitsignals/bot.py`, find:
```python
from run import get_signal, format_telegram_message
```
Replace with:
```python
from run import get_signal, format_telegram_message
from quick_engine import get_quick_signal, format_quick_message
```

- [ ] **Step 2: Add `cmd_signal_quick` after `cmd_signal` in `bot.py`**

```python
async def cmd_signal_quick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    state = load_state()
    symbol = args[0].upper() if args else state["symbols"][0]
    await update.message.reply_text(f"⚡ Fetching quick signal for {symbol}...")
    try:
        result = get_quick_signal(symbol)
        if result.get("suppressed"):
            reason = result.get("reason", "No clear direction")
            await update.message.reply_text(
                f"No clear direction — skipping quick signal.\n({reason})"
            )
            return
        msg = format_quick_message(result["symbol"], result)
        await update.message.reply_text(msg, parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"Error fetching quick signal for {symbol}: {e}")
```

- [ ] **Step 3: Register the handler in `main()`**

In `main()`, after `app.add_handler(CommandHandler("signal", cmd_signal))`, add:
```python
app.add_handler(CommandHandler("signal_quick", cmd_signal_quick))
```

- [ ] **Step 4: Add `/signal_quick` to the `/help` text**

In `cmd_help`, find the `/help` entry line and insert before it:
```python
        "<b>/signal_quick [SYMBOL]</b>\n"
        "  Get a quick scalp signal (10-15 min hold) with TP1/TP2/SL and trend meter.\n"
        "  Usage: <code>/signal_quick</code> or <code>/signal_quick ETHUSDT</code>\n"
        "\n"
```

- [ ] **Step 5: Verify bot imports cleanly**

```bash
python3 -c "import bot; print('OK')"
```

Expected: `OK`

- [ ] **Step 6: Commit**

```bash
git add bot.py && git commit -m "feat: add /signal_quick command to Telegram bot"
```
