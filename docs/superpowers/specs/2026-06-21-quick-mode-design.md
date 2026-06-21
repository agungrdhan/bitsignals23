# Quick Mode Signal — Design Spec
Date: 2026-06-21

## Goal
Add a `/signal-quick` Telegram command that produces a 10–15 minute scalp signal with a trend meter, structure-based TP/SL (minimum 1.5 RR on TP1), and a clean, action-focused message format.

---

## Architecture

### New file: `quick_engine.py`
Owns all quick-mode logic. No changes to `engine.py`, `run.py`, `indicators.py`, or `manipulation.py`.

| Function | Signature | Returns |
|---|---|---|
| `get_quick_signal(symbol)` | `str -> dict` | Full quick report dict |
| `format_quick_message(symbol, result)` | `str, dict -> str` | HTML-formatted Telegram string |

### Modified file: `bot.py`
One new async handler `cmd_signal_quick` registered as `/signal-quick`. Calls `get_quick_signal(symbol)` and sends the formatted message. Pattern is identical to the existing `/signal` handler.

### Unchanged files
`engine.py`, `run.py`, `indicators.py`, `manipulation.py`

---

## Timeframes

| Timeframe | Binance interval | Role |
|---|---|---|
| H4 | `4h` | Trend meter input only (not shown as a signal row) |
| H1 | `1h` | Trend context |
| 30m | `30m` | Setup |
| 1m | `1m` | Trigger / execution |

All data from `https://fapi.binance.com/fapi/v1/klines`. Limit: 300 candles per timeframe.

---

## Trend Meter

Reads from H4 + H1 only. Displayed as `▲ STRONG`, `▲ WEAK`, `▼ STRONG`, or `▼ WEAK`.

**Direction:** taken from H1 score sign (positive = ▲, negative = ▼). If H1 score is within ±0.05 (flat), the signal is suppressed and the bot replies: `No clear direction on H1 — skipping quick signal.`

**Strength logic:**
```
STRONG → H4 EMA stack clean (ema_stack returns ±1) AND H1 ADX ≥ 25
          AND H4 and H1 agree on direction (same sign score)
WEAK   → any of: H4 EMA stack mixed (0), H1 ADX < 25,
          H4 and H1 disagree on direction
```

**Confidence adjustment:** if trend meter is WEAK, subtract 10 points from confidence score.

---

## Signal Rows

Three timeframes run through the existing `analyze_timeframe()` from `engine.py` (reused, not duplicated). Each row shows its score and a one-word role label:

```
H1  : LONG  (+0.82)  — trend context
30m : LONG  (+0.61)  — setup confirmed
1m  : LONG  (+0.34)  — trigger active
```

Overall direction and confidence come from the **30m** as primary (setup timeframe), cross-checked against H1 trend and 1m trigger.

---

## TP / SL Calculation

All levels derived from **1m chart fractal S/R** via the existing `fractal_levels()` and `nearest_sr()` functions in `indicators.py`.

**Entry price** = `df_1m["close"].iloc[-1]` (latest 1m close).

### For LONG:
- **SL** = nearest fractal support below current price
- `sl_dist` = `entry_price − SL`
- **TP1** = `max(nearest_fractal_resistance, entry + 1.5 × sl_dist)`
- **TP2** = next fractal resistance above TP1; fallback = `TP1 + sl_dist`

### For SHORT:
- **SL** = nearest fractal resistance above current price
- `sl_dist` = `SL − entry_price`
- **TP1** = `min(nearest_fractal_support, entry − 1.5 × sl_dist)`
- **TP2** = next fractal support below TP1; fallback = `TP1 − sl_dist`

### Fallback (insufficient 1m structure data):
If `fractal_levels()` returns fewer than 2 usable levels, use ATR-based levels from the 1m chart:
- SL = `entry − 1.0 × ATR`
- TP1 = `entry + 1.5 × ATR`
- TP2 = `entry + 3.0 × ATR`
Append `(ATR est.)` label to affected levels in the message.

### RR display:
```
RR = (TP − entry) / (entry − SL)   [LONG]
RR = (entry − TP) / (SL − entry)   [SHORT]
```
TP1 RR is always ≥ 1.5 by construction.

---

## Telegram Message Format

```
⚡ QUICK MODE — BTCUSDT (10-15 min)

<b>▲ LONG  72.0%</b>
Trend: ▲ STRONG  (H4 aligned, ADX 31)

H1  : LONG  (+0.82)  — trend context
30m : LONG  (+0.61)  — setup confirmed
1m  : LONG  (+0.34)  — trigger active

SL:  64,210  (-0.28%)
TP1: 64,500  (+0.45%)  RR 1.6
TP2: 64,750  (+0.84%)  RR 3.0

Regime: FOLLOW TREND
Manip Risk: 18/100

<i>Quick mode: tight hold 10-15 min. Exit at TP1 if momentum fades.</i>
```

### Conditional warning lines (inserted after Trend line):
- If trend meter is WEAK: `⚠ Low conviction — consider skipping`
- If Manip Risk > 50: `⚠ High manipulation risk`

---

## `/signal-quick` Command Behaviour

- No args → uses `BTCUSDT` as default
- With arg → `/signal-quick ETHUSDT` fetches that symbol
- Does NOT send on a schedule — on-demand only
- On fetch error → replies with `Error fetching {symbol}: {e}`

---

## Out of Scope
- Scheduled quick-mode signals
- Quick-mode watchlist management
- Backtesting quick-mode accuracy
- Orderbook integration
