import json
import logging
import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from run import get_signal, format_telegram_message
from quick_engine import get_quick_signal, format_quick_message
from mt5_data import get_mt5_signal, get_mt5_quick_signal, format_gold_quick_message

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logging.basicConfig(level=logging.INFO)

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
STATE_FILE = "state.json"
DEFAULT_STATE = {"symbols": ["BTCUSDT"], "interval": 5, "paused": False}

last_known: dict = {}
MIN_CONFIDENCE      = 60   # minimum for SHORT signals
MIN_CONFIDENCE_LONG = 70   # stricter bar for LONG signals (counter-trend risk when D1 bearish)

CRYPTO_SUFFIXES = ("USDT", "BTC", "ETH", "BNB", "BUSD", "USDC")


def _is_mt5_symbol(symbol: str) -> bool:
    return not any(symbol.endswith(s) for s in CRYPTO_SUFFIXES)

CONFIDENCE_EXPLANATION = (
    "\n\n"
    "<b>What is Confidence?</b>\n"
    "Confidence (0–100%) measures how strongly all indicators agree on a direction — "
    "trend, momentum, volume, and market structure all vote. Higher = more alignment.\n\n"
    "<b>Why ≥60%?</b>\n"
    "Below 60% the indicators are conflicted and the signal is likely noise. "
    "Waiting for ≥60% filters weak setups and reduces false entries. "
    "Do not trade below this threshold."
)


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return DEFAULT_STATE.copy()


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


async def _do_signal(symbol: str, update: Update):
    await update.message.reply_text(f"Fetching {symbol}...")
    try:
        r = get_signal(symbol)
        if r["rep"]["confidence"] < MIN_CONFIDENCE:
            await update.message.reply_text(
                f"⛔ <b>{symbol}</b> — No signal.\n"
                f"Confidence <b>{r['rep']['confidence']}%</b> is below the {MIN_CONFIDENCE}% threshold."
                + CONFIDENCE_EXPLANATION,
                parse_mode="HTML",
            )
            return
        msg = format_telegram_message(
            r["symbol"], r["rep"], r["tf_results"], r["funding"],
            tp_sl=r.get("tp_sl"), candle_patterns=r.get("candle_patterns")
        )
        await update.message.reply_text(msg, parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"Error fetching {symbol}: {e}")


async def _do_quick_signal(symbol: str, update: Update):
    await update.message.reply_text(f"⚡ Fetching quick signal for {symbol}...")
    try:
        result = get_quick_signal(symbol)
        if result.get("suppressed"):
            reason = result.get("reason", "No clear direction")
            await update.message.reply_text(
                f"No clear direction — skipping quick signal.\n({reason})"
            )
            return
        if result["confidence"] < MIN_CONFIDENCE:
            await update.message.reply_text(
                f"⛔ <b>{symbol}</b> — No quick signal.\n"
                f"Confidence <b>{result['confidence']}%</b> is below the {MIN_CONFIDENCE}% threshold."
                + CONFIDENCE_EXPLANATION,
                parse_mode="HTML",
            )
            return
        msg = format_quick_message(result["symbol"], result)
        await update.message.reply_text(msg, parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"Error fetching quick signal for {symbol}: {e}")


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "<b>📊 Bitsignals Bot — Command Reference</b>\n"
        "\n"
        "<b>Signals — All watchlist symbols</b>\n"
        "  <code>/signal</code>  — Default signal for all watched symbols\n"
        "\n"
        "<b>Signals — BTC</b>\n"
        "  <code>/signal_btc</code>       — Default signal for BTCUSDT\n"
        "  <code>/signal_quick_btc</code> — Quick scalp signal for BTCUSDT (10-15 min)\n"
        "\n"
        "<b>Signals — ETH</b>\n"
        "  <code>/signal_eth</code>       — Default signal for ETHUSDT\n"
        "  <code>/signal_quick_eth</code> — Quick scalp signal for ETHUSDT (10-15 min)\n"
        "\n"
        "<b>Signals — XAUUSD (MT5/Exness)</b>\n"
        "  <code>/signal_xauusd</code>       — Default signal for XAUUSD\n"
        "  <code>/signal_quick_xauusd</code> — Quick scalp signal for XAUUSD (10-15 min)\n"
        "\n"
        "<b>Watchlist</b>\n"
        "  <code>/add SYMBOL</code>    — Add a symbol, e.g. <code>/add SOLUSDT</code>\n"
        "  <code>/remove SYMBOL</code> — Remove a symbol\n"
        "  <code>/list</code>          — Show all watched symbols\n"
        "\n"
        "<b>Scheduler</b>\n"
        "  <code>/pause</code>            — Stop auto signals\n"
        "  <code>/resume</code>           — Resume auto signals\n"
        "  <code>/interval MINUTES</code> — Set check frequency (min 5), e.g. <code>/interval 10</code>\n"
        "  <code>/status</code>           — Show running state, interval, and watchlist\n"
        "\n"
        "<b>/help</b>  — Show this message\n"
        "\n"
        "<i>Auto alerts fire when confidence crosses ≥60%, direction flips, or confidence shifts 15%+.</i>"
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
            r = get_mt5_signal(symbol) if _is_mt5_symbol(symbol) else get_signal(symbol)
            rep = r["rep"]
            direction = rep["direction"]
            confidence = rep["confidence"]

            prev = last_known.get(symbol)
            prev_conf = prev["confidence"] if prev else None
            prev_dir = prev["direction"] if prev else None

            last_known[symbol] = {"direction": direction, "confidence": confidence}

            min_conf = MIN_CONFIDENCE_LONG if direction == "LONG" else MIN_CONFIDENCE
            if confidence < min_conf:
                continue

            if prev is None or (prev_conf < (MIN_CONFIDENCE_LONG if prev_dir == "LONG" else MIN_CONFIDENCE)):
                prefix = "🔔 NEW SIGNAL"
            elif prev_dir != direction:
                prefix = "⚡ DIRECTION CHANGE"
            elif abs(prev_conf - confidence) >= 15:
                prefix = "⚡ CONFIDENCE SHIFT"
            else:
                continue  # same signal, nothing new to report

            msg = format_telegram_message(
                r["symbol"], rep, r["tf_results"], r["funding"],
                prefix=prefix, tp_sl=r.get("tp_sl"), candle_patterns=r.get("candle_patterns"),
                pa_notes=r.get("pa_notes"),
            )
            await context.bot.send_message(chat_id=CHAT_ID, text=msg, parse_mode="HTML")
        except Exception as e:
            await context.bot.send_message(
                chat_id=CHAT_ID, text=f"Error fetching {symbol}: {e}"
            )


async def cmd_signal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = load_state()
    symbols = [context.args[0].upper()] if context.args else state["symbols"]
    for symbol in symbols:
        await _do_signal(symbol, update)


async def cmd_signal_btc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _do_signal("BTCUSDT", update)


async def cmd_signal_eth(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _do_signal("ETHUSDT", update)


async def cmd_signal_quick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    symbol = context.args[0].upper() if context.args else "BTCUSDT"
    await _do_quick_signal(symbol, update)


async def cmd_signal_quick_btc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _do_quick_signal("BTCUSDT", update)


async def cmd_signal_quick_eth(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _do_quick_signal("ETHUSDT", update)


async def _do_mt5_signal(symbol: str, update: Update):
    await update.message.reply_text(f"Fetching {symbol} from MT5...")
    try:
        r = get_mt5_signal(symbol)
        direction  = r["rep"]["direction"]
        conf       = r["rep"]["confidence"]
        min_conf   = MIN_CONFIDENCE_LONG if direction == "LONG" else MIN_CONFIDENCE
        if conf < min_conf:
            await update.message.reply_text(
                f"⛔ <b>{symbol}</b> — No signal.\n"
                f"Confidence <b>{conf}%</b> is below the {min_conf}% threshold"
                f" (LONG requires {MIN_CONFIDENCE_LONG}%)."
                + CONFIDENCE_EXPLANATION,
                parse_mode="HTML",
            )
            return
        msg = format_telegram_message(
            r["symbol"], r["rep"], r["tf_results"], r["funding"],
            tp_sl=r.get("tp_sl"), candle_patterns=r.get("candle_patterns"),
            pa_notes=r.get("pa_notes"),
        )
        await update.message.reply_text(msg, parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"Error fetching {symbol} from MT5: {e}")


async def _do_mt5_quick_signal(symbol: str, update: Update):
    await update.message.reply_text(f"⚡ Fetching quick MT5 signal for {symbol}...")
    try:
        result = get_mt5_quick_signal(symbol)
        if result.get("suppressed"):
            reason = result.get("reason", "No clear direction")
            await update.message.reply_text(
                f"No clear direction — skipping quick signal.\n({reason})"
            )
            return
        direction = result.get("direction", "")
        conf      = result["confidence"]
        min_conf  = MIN_CONFIDENCE_LONG if direction == "LONG" else MIN_CONFIDENCE
        if conf < min_conf:
            await update.message.reply_text(
                f"⛔ <b>{symbol}</b> — No quick signal.\n"
                f"Confidence <b>{conf}%</b> is below the {min_conf}% threshold"
                f" (LONG requires {MIN_CONFIDENCE_LONG}%).",
                parse_mode="HTML",
            )
            return
        from quick_engine import format_quick_message
        msg = format_gold_quick_message(result["symbol"], result)
        await update.message.reply_text(msg, parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"Error fetching quick signal for {symbol} from MT5: {e}")


async def cmd_signal_xauusd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _do_mt5_signal("XAUUSDm", update)


async def cmd_signal_quick_xauusd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _do_mt5_quick_signal("XAUUSDm", update)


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
        if _is_mt5_symbol(symbol):
            get_mt5_signal(symbol)  # validate symbol exists in MT5
        else:
            get_signal(symbol)      # validate symbol exists on Binance Futures
    except Exception as e:
        source = "MT5" if _is_mt5_symbol(symbol) else "Binance Futures"
        await update.message.reply_text(f"Symbol {symbol} not found on {source}: {e}")
        return
    state["symbols"].append(symbol)
    save_state(state)
    await update.message.reply_text(f"Added {symbol} to watchlist.")


async def cmd_remove(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /remove SYMBOL  e.g. /remove SOLUSDT")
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
        await update.message.reply_text("Usage: /interval MINUTES  e.g. /interval 10")
        return
    minutes = int(context.args[0])
    if minutes < 5:
        await update.message.reply_text("Interval must be at least 5 minutes.")
        return
    state = load_state()
    state["interval"] = minutes
    save_state(state)
    for job in context.job_queue.get_jobs_by_name("scheduler"):
        job.schedule_removal()
    context.job_queue.run_repeating(
        scheduler_job, interval=minutes * 60, first=minutes * 60, name="scheduler"
    )
    await update.message.reply_text(f"Interval set to {minutes} minutes. Takes effect now.")


def main():
    state = load_state()
    save_state(state)

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("signal", cmd_signal))
    app.add_handler(CommandHandler("signal_btc", cmd_signal_btc))
    app.add_handler(CommandHandler("signal_eth", cmd_signal_eth))
    app.add_handler(CommandHandler("signal_quick", cmd_signal_quick))
    app.add_handler(CommandHandler("signal_quick_btc", cmd_signal_quick_btc))
    app.add_handler(CommandHandler("signal_quick_eth", cmd_signal_quick_eth))
    app.add_handler(CommandHandler("signal_xauusd", cmd_signal_xauusd))
    app.add_handler(CommandHandler("signal_quick_xauusd", cmd_signal_quick_xauusd))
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
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
