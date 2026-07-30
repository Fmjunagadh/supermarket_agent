"""
Telegram front door. Long-polling (simplest reliable option for a
single-shop bot on a small VPS — no public HTTPS endpoint needed).

Idempotency has two layers, matching the brief's "Telegram redelivers
updates" requirement:
  1. Outer layer (here): update.update_id is checked against
     processed_updates before we do anything, so a fully-redelivered
     update short-circuits immediately.
  2. Inner layer (control_loop / billing_tools): the SAME update_id is
     passed through as the idempotency_key for finalize_bill /
     receive_stock, so even a *partial* retry (e.g. we crashed after
     calling the model but before replying, and Telegram redelivers)
     can't double-decrement stock — the tool call itself is a no-op replay.
"""
import os
import logging
from dotenv import load_dotenv

load_dotenv()  # belt-and-suspenders: also loaded by agent.control_loop, but this
                # is the actual entry point, so don't depend on import order for it.

from telegram import Update
from telegram.ext import Application, MessageHandler, ContextTypes, filters

from db.database import init_db
from agent.control_loop import run_turn
from agent.chat_store import load_history, save_history, already_processed, mark_processed

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("supermarket_ops_bot")

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    update_id = update.update_id
    chat_id = update.effective_chat.id
    text = update.message.text

    # Layer 1 idempotency: fully-seen update -> ignore outright.
    if already_processed(update_id):
        logger.info(f"Skipping already-processed update {update_id}")
        return

    await context.bot.send_chat_action(chat_id=chat_id, action="typing")

    history = load_history(chat_id)
    idempotency_key = f"tg-update-{update_id}"

    try:
        reply_text, updated_history, generated_files = run_turn(history, text, idempotency_key)
    except Exception:
        logger.exception("control loop failed")
        await update.message.reply_text(
            "Something went wrong on my end — nothing was changed. Please try again."
        )
        return

    save_history(chat_id, updated_history)
    mark_processed(update_id, chat_id, reply_text)

    # Last line of defense: Telegram rejects an empty message outright.
    await update.message.reply_text(reply_text.strip() or "Done.")

    for path in generated_files:
        if os.path.isfile(path):
            with open(path, "rb") as f:
                await update.message.reply_document(document=f, filename=os.path.basename(path))


def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("Supermarket Ops Agent bot starting (long polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()