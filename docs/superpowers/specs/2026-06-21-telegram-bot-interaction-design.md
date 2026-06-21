# Telegram Bot Interaction — Design Spec
Date: 2026-06-21

## Goal
Upgrade the bitsignals Telegram integration from a one-way hourly push to a fully interactive bot: on-demand signals, multi-symbol watchlist, scheduler control, and change alerts.

## Architecture

### Files
| File | Responsibility |
|---|---|
| `run.py` | Refactored: `get_signal(symbol) -> dict` only. No printing, no Telegram. Fetches futures data and returns the full report dict. |
| `bot.py` | New entry point. Owns all Telegram logic: command handlers, job queue scheduler, alert-on-change logic. Run this instead of `run.py`. |
| `state.json` | Persisted state: tracked symbols list, interval in minutes, paused flag. Loaded on startup, saved on every change. |
| `engine.py` | Unchanged. |
| `indicators.py` | Unchanged. |
| `manipulation.py` | Unchanged. |

### Data Source
All market data (klines + funding rate) comes from Binance **futures** (`fapi.binance.com`). The current spot endpoint (`api.binance.com`) in `run.py` is removed. This applies to all symbols including BTCUSDT.

### Dependency
```
pip install python-telegram-bot
```
Uses the built-in `ApplicationBuilder`, `CommandHandler`, and `JobQueue` from `python-telegram-bot` v20+.

---

## Commands

| Command | Behavior |
|---|---|
| `/signal` | Fetch and send signal for all tracked symbols immediately |
| `/signal ETHUSDT` | Fetch and send signal for a specific symbol on demand |
| `/add ETHUSDT` | Add symbol to the hourly watchlist and save state |
| `/remove ETHUSDT` | Remove symbol from the watchlist and save state |
| `/list` | Reply with all currently tracked symbols |
| `/pause` | Stop scheduled hourly sends; manual `/signal` still works |
| `/resume` | Re-enable scheduled sends |
| `/interval 30` | Set send interval in minutes (minimum 5); takes effect on next cycle |
| `/status` | Show paused/running state, current interval, and tracked symbols |

Default state on first run: symbols = `["BTCUSDT"]`, interval = 60 minutes, paused = false.

---

## Scheduler

The job queue runs a recurring job at the configured interval. On each tick:
1. Skip all sends if `paused = true`.
2. For each tracked symbol, call `get_signal(symbol)`.
3. Compare result to last known state (direction + confidence) stored in memory.
4. Send the regular signal message.
5. If direction flipped OR confidence changed by ≥ 15 points, prepend an `⚡ SIGNAL CHANGE` alert to the message.

Last-known state is kept in memory (not persisted) — it resets on restart, which is acceptable.

---

## Message Format

```
⚡ SIGNAL CHANGE  ← only when direction flips or confidence delta ≥ 15%

<b>BTCUSDT  ▲ LONG  77.5%</b>

Funding: +0.0047%  |  ATR: 0.38%
Regime: <b>REVERSAL</b>
Hold: Scalp/Intraday (2–12 h)
Manip Risk: 22/100
⚠ Swept liquidity above resistance...

Timeframes:
  H4: SHORT (-0.01)
  H1: LONG (+0.82)
  M15: LONG (+0.69)

<i>Not financial advice. Always use a stop.</i>
```

HTML parse mode (same as current).

---

## Error Handling

| Scenario | Behavior |
|---|---|
| Fetch fails for one symbol | Skip that symbol, send short error message to chat; rest of watchlist continues |
| Telegram send fails | Log to console, skip silently; retry next cycle |
| Invalid symbol in `/add` or `/signal` | Attempt fetch; if Binance returns error, reply with "Symbol not found on Binance Futures" |
| `/interval` with value < 5 or non-numeric | Reply with "Interval must be a number ≥ 5 minutes" |
| `/remove` on symbol not in list | Reply with "Symbol not in watchlist" |

---

## Out of Scope
- Webhook mode (long polling is sufficient for personal use)
- Price alerts / TP-SL targets
- Multiple chat IDs / user management
- Backtesting commands
