import json
import logging
import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from run import get_signal, format_telegram_message
from quick_engine import get_quick_signal, format_quick_message

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logging.basicConfig(level=logging.INFO)

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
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


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "<b>📊 Bitsignals Bot — Command Reference</b>\n"
        "\n"
        "<b>/signal</b>\n"
        "  Get the latest signal for all watched symbols right now.\n"
        "  Usage: <code>/signal</code>\n"
        "\n"
        "<b>/signal [SYMBOL]</b>\n"
        "  Get a signal for any specific futures symbol on demand.\n"
        "  Usage: <code>/signal ETHUSDT</code>\n"
        "\n"
        "<b>/signal_quick [SYMBOL]</b>\n"
        "  Get a quick scalp signal (10-15 min hold) with TP1/TP2/SL and trend meter.\n"
        "  Usage: <code>/signal_quick</code> or <code>/signal_quick ETHUSDT</code>\n"
        "\n"
        "<b>/add [SYMBOL]</b>\n"
        "  Add a symbol to your hourly watchlist.\n"
        "  Usage: <code>/add SOLUSDT</code>\n"
        "\n"
        "<b>/remove [SYMBOL]</b>\n"
        "  Remove a symbol from your watchlist.\n"
        "  Usage: <code>/remove SOLUSDT</code>\n"
        "\n"
        "<b>/list</b>\n"
        "  Show all symbols currently on your watchlist.\n"
        "  Usage: <code>/list</code>\n"
        "\n"
        "<b>/pause</b>\n"
        "  Stop the scheduled hourly signals. You can still use /signal manually.\n"
        "  Usage: <code>/pause</code>\n"
        "\n"
        "<b>/resume</b>\n"
        "  Re-enable scheduled signals after a pause.\n"
        "  Usage: <code>/resume</code>\n"
        "\n"
        "<b>/interval [MINUTES]</b>\n"
        "  Change how often signals are sent automatically (minimum 5 minutes).\n"
        "  Usage: <code>/interval 30</code>\n"
        "\n"
        "<b>/status</b>\n"
        "  Show the current bot state: running/paused, interval, and watched symbols.\n"
        "  Usage: <code>/status</code>\n"
        "\n"
        "<b>/help</b>\n"
        "  Show this message.\n"
        "\n"
        "<i>⚡ SIGNAL CHANGE alerts are sent automatically when a symbol's direction flips or confidence shifts by 15%+.</i>"
    )
    await update.message.reply_text(text, parse_mode="HTML")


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


async def cmd_signal_quick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    state = load_state()
    if not args and not state["symbols"]:
        await update.message.reply_text("No symbols in watchlist. Use /add SYMBOL first.")
        return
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


def main():
    state = load_state()
    save_state(state)  # ensure state.json exists

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("signal", cmd_signal))
    app.add_handler(CommandHandler("signal_quick", cmd_signal_quick))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("remove", cmd_remove))
    app.add_handler(CommandHandler("pause", cmd_pause))
    app.add_handler(CommandHandler("resume", cmd_resume))
    app.add_handler(CommandHandler("interval", cmd_interval))

    app.job_queue.run_repeating(
        scheduler_job,
        interval=state["interval"] * 60,
        first=state["interval"] * 60,
        name="scheduler",
    )

    print("Bot started. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
