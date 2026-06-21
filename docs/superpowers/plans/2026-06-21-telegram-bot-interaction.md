# Telegram Bot Interaction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the bitsignals Telegram integration to a fully interactive bot with on-demand signals, multi-symbol watchlist, scheduler control, and change alerts.

**Architecture:** Refactor `run.py` into a pure signal engine (`get_signal(symbol)`), then build `bot.py` as the new entry point using `python-telegram-bot` v20 with async command handlers and a job queue scheduler. State (symbols, interval, paused) is persisted to `state.json`.

**Tech Stack:** python-telegram-bot v20+, requests, pandas, numpy (all existing except telegram lib)

## Global Constraints

- All market data from Binance **futures** only: `https://fapi.binance.com`
- Token: `TELEGRAM_TOKEN_REDACTED`
- Chat ID: `1697248403`
- Minimum scheduler interval: 5 minutes
- HTML parse mode for all Telegram messages
- `engine.py`, `indicators.py`, `manipulation.py` — do NOT modify

---

## File Map

| File | Action | Responsibility |
|---|---|---|
| `run.py` | Modify | Pure signal engine: `get_signal(symbol)`, `format_telegram_message()`, `fetch_klines()` (futures), `fetch_funding()`. No printing, no Telegram, no loop. |
| `bot.py` | Create | Entry point: app setup, all command handlers, scheduler job, alert-on-change logic, state load/save. |
| `state.json` | Auto-created at runtime | Persisted state — do not create manually. |

---

### Task 1: Refactor run.py into pure signal engine

**Files:**
- Modify: `run.py`

**Interfaces:**
- Produces:
  - `get_signal(symbol: str) -> dict` — keys: `symbol`, `rep`, `tf_results`, `funding`
  - `format_telegram_message(symbol: str, rep: dict, tf_results: dict, funding: float | None) -> str`
  - `fetch_klines(symbol, interval, limit=300) -> pd.DataFrame` (now from fapi)
  - `fetch_funding(symbol) -> float | None` (unchanged)
  - `TF_MAP`, `FAPI` constants

- [ ] **Step 1: Replace run.py with the refactored version**

Replace the entire contents of `run.py` with:

```python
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
```

- [ ] **Step 2: Verify the refactor works from the terminal**

```bash
python3 -c "from run import get_signal, format_telegram_message; r = get_signal('BTCUSDT'); print(format_telegram_message(r['symbol'], r['rep'], r['tf_results'], r['funding']))"
```

Expected: prints a formatted signal message for BTCUSDT with no errors.

- [ ] **Step 3: Commit**

```bash
git init && git add run.py && git commit -m "refactor: run.py into pure signal engine using futures endpoint"
```

---

### Task 2: Install dependency and create bot.py skeleton with state management

**Files:**
- Create: `bot.py`

**Interfaces:**
- Consumes: `get_signal`, `format_telegram_message` from `run.py`
- Produces:
  - `load_state() -> dict` — keys: `symbols: list[str]`, `interval: int`, `paused: bool`
  - `save_state(state: dict) -> None`
  - `TELEGRAM_TOKEN: str`, `CHAT_ID: str`
  - `last_known: dict` — in-memory `{symbol: {"direction": str, "confidence": float}}`

- [ ] **Step 1: Install python-telegram-bot**

```bash
pip3 install "python-telegram-bot>=20.0"
```

Expected: Successfully installed python-telegram-bot (version 20.x or higher)

- [ ] **Step 2: Create bot.py with skeleton and state management**

Create `bot.py`:

```python
import json
import logging
import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from run import get_signal, format_telegram_message

logging.basicConfig(level=logging.INFO)

TELEGRAM_TOKEN = "TELEGRAM_TOKEN_REDACTED"
CHAT_ID = "1697248403"
STATE_FILE = "state.json"
DEFAULT_STATE = {"symbols": ["BTCUSDT"], "interval": 60, "paused": False}

last_known: dict = {}


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return DEFAULT_STATE.copy()


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = load_state()
    status = "⏸ Paused" if state["paused"] else "▶ Running"
    symbols = ", ".join(state["symbols"]) or "none"
    await update.message.reply_text(
        f"Status: {status}\nInterval: every {state['interval']} min\nWatching: {symbols}"
    )


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = load_state()
    symbols = "\n".join(f"• {s}" for s in state["symbols"]) or "No symbols tracked."
    await update.message.reply_text(symbols)


def main():
    state = load_state()
    save_state(state)  # ensure state.json exists

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("list", cmd_list))

    print("Bot started. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Verify bot starts and responds to /status and /list**

```bash
python3 bot.py
```

Open Telegram, send `/status` and `/list` to your bot. Expected replies:
- `/status` → `Status: ▶ Running\nInterval: every 60 min\nWatching: BTCUSDT`
- `/list` → `• BTCUSDT`

Stop with Ctrl+C.

- [ ] **Step 4: Commit**

```bash
git add bot.py && git commit -m "feat: bot.py skeleton with state management, /status and /list"
```

---

### Task 3: Add /signal, /add, /remove, /pause, /resume, /interval commands

**Files:**
- Modify: `bot.py`

**Interfaces:**
- Consumes: `load_state`, `save_state`, `get_signal`, `format_telegram_message` (all from previous tasks)

- [ ] **Step 1: Add all command handlers to bot.py**

Add these functions after `cmd_list` and before `main()`:

```python
async def cmd_signal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    state = load_state()
    symbols = [args[0].upper()] if args else state["symbols"]
    for symbol in symbols:
        await update.message.reply_text(f"Fetching {symbol}...")
        try:
            r = get_signal(symbol)
            msg = format_telegram_message(r["symbol"], r["rep"], r["tf_results"], r["funding"])
            await update.message.reply_text(msg, parse_mode="HTML")
        except Exception as e:
            await update.message.reply_text(f"Error fetching {symbol}: {e}")


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /add SYMBOL  e.g. /add ETHUSDT")
        return
    symbol = context.args[0].upper()
    state = load_state()
    if symbol in state["symbols"]:
        await update.message.reply_text(f"{symbol} is already in the watchlist.")
        return
    try:
        get_signal(symbol)  # validate symbol exists on Binance Futures
    except Exception:
        await update.message.reply_text(f"Symbol {symbol} not found on Binance Futures.")
        return
    state["symbols"].append(symbol)
    save_state(state)
    await update.message.reply_text(f"Added {symbol} to watchlist.")


async def cmd_remove(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /remove SYMBOL  e.g. /remove ETHUSDT")
        return
    symbol = context.args[0].upper()
    state = load_state()
    if symbol not in state["symbols"]:
        await update.message.reply_text(f"{symbol} is not in the watchlist.")
        return
    state["symbols"].remove(symbol)
    save_state(state)
    await update.message.reply_text(f"Removed {symbol} from watchlist.")


async def cmd_pause(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = load_state()
    state["paused"] = True
    save_state(state)
    await update.message.reply_text("⏸ Scheduler paused. Use /resume to restart.")


async def cmd_resume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = load_state()
    state["paused"] = False
    save_state(state)
    await update.message.reply_text("▶ Scheduler resumed.")


async def cmd_interval(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /interval MINUTES  e.g. /interval 30")
        return
    minutes = int(context.args[0])
    if minutes < 5:
        await update.message.reply_text("Interval must be at least 5 minutes.")
        return
    state = load_state()
    state["interval"] = minutes
    save_state(state)
    # reschedule the running job
    for job in context.job_queue.get_jobs_by_name("scheduler"):
        job.schedule_removal()
    context.job_queue.run_repeating(
        scheduler_job, interval=minutes * 60, first=minutes * 60, name="scheduler"
    )
    await update.message.reply_text(f"Interval set to {minutes} minutes. Takes effect now.")
```

- [ ] **Step 2: Register the new handlers in main()**

Replace the handler registration block in `main()` with:

```python
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("signal", cmd_signal))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("remove", cmd_remove))
    app.add_handler(CommandHandler("pause", cmd_pause))
    app.add_handler(CommandHandler("resume", cmd_resume))
    app.add_handler(CommandHandler("interval", cmd_interval))
```

Note: `scheduler_job` is referenced in `cmd_interval` but defined in Task 4 — add a forward reference placeholder for now (it will be filled in Task 4). The bot can be tested for all commands except `/interval`'s reschedule until Task 4 is done.

- [ ] **Step 3: Verify commands work**

```bash
python3 bot.py
```

Test in Telegram:
- `/signal` → fetches BTCUSDT and replies with formatted message
- `/signal ETHUSDT` → fetches ETHUSDT signal
- `/add ETHUSDT` → "Added ETHUSDT to watchlist."
- `/list` → shows BTCUSDT and ETHUSDT
- `/remove ETHUSDT` → "Removed ETHUSDT from watchlist."
- `/pause` → "⏸ Scheduler paused."
- `/resume` → "▶ Scheduler resumed."
- `/interval 30` → will error until Task 4 (scheduler_job not defined) — that's expected

Stop with Ctrl+C.

- [ ] **Step 4: Commit**

```bash
git add bot.py && git commit -m "feat: add /signal /add /remove /pause /resume /interval commands"
```

---

### Task 4: Scheduler job with alert-on-change logic

**Files:**
- Modify: `bot.py`

**Interfaces:**
- Consumes: `load_state`, `get_signal`, `format_telegram_message`, `last_known`, `CHAT_ID`
- Produces: `scheduler_job(context)` async function used by job queue and `/interval`

- [ ] **Step 1: Add scheduler_job function to bot.py**

Add this function **before** `cmd_signal` (so `/interval` can reference it):

```python
async def scheduler_job(context: ContextTypes.DEFAULT_TYPE):
    state = load_state()
    if state["paused"]:
        return
    for symbol in state["symbols"]:
        try:
            r = get_signal(symbol)
            rep = r["rep"]
            direction = rep["direction"]
            confidence = rep["confidence"]

            prefix = ""
            prev = last_known.get(symbol)
            if prev:
                dir_changed = prev["direction"] != direction
                conf_delta = abs(prev["confidence"] - confidence) >= 15
                if dir_changed or conf_delta:
                    prefix = "⚡ SIGNAL CHANGE"

            last_known[symbol] = {"direction": direction, "confidence": confidence}

            msg = format_telegram_message(
                r["symbol"], rep, r["tf_results"], r["funding"], prefix=prefix
            )
            await context.bot.send_message(chat_id=CHAT_ID, text=msg, parse_mode="HTML")
        except Exception as e:
            await context.bot.send_message(
                chat_id=CHAT_ID, text=f"Error fetching {symbol}: {e}"
            )
```

- [ ] **Step 2: Wire scheduler into main()**

Add this block inside `main()`, after the handler registrations and before `app.run_polling()`:

```python
    state = load_state()
    app.job_queue.run_repeating(
        scheduler_job,
        interval=state["interval"] * 60,
        first=10,
        name="scheduler",
    )
```

`first=10` sends the first signal 10 seconds after the bot starts so you can confirm it's working without waiting an hour.

- [ ] **Step 3: Verify scheduler and change alerts**

```bash
python3 bot.py
```

Expected within ~10 seconds: Telegram receives the scheduled signal for BTCUSDT (and any other tracked symbols).

Test `/interval 5` — bot should reschedule and send again after 5 minutes.

Test `/pause` then wait — no messages arrive. Test `/resume` — messages resume on next tick.

- [ ] **Step 4: Verify full bot.py looks correct**

The final `main()` function should look like this:

```python
def main():
    state = load_state()
    save_state(state)

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("signal", cmd_signal))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("remove", cmd_remove))
    app.add_handler(CommandHandler("pause", cmd_pause))
    app.add_handler(CommandHandler("resume", cmd_resume))
    app.add_handler(CommandHandler("interval", cmd_interval))

    app.job_queue.run_repeating(
        scheduler_job,
        interval=state["interval"] * 60,
        first=10,
        name="scheduler",
    )

    print("Bot started. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Commit**

```bash
git add bot.py && git commit -m "feat: hourly scheduler with alert-on-change detection"
```
