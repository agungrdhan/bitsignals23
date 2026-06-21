import json
import logging
import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from run import get_signal, format_telegram_message

logging.basicConfig(level=logging.INFO)

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "TELEGRAM_TOKEN_REDACTED")
CHAT_ID = os.environ.get("CHAT_ID", "1697248403")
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
