"""Telegram command handlers. Replies use HTML and the same text as the CLI demo."""

import logging

from telegram import LinkPreviewOptions, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from bot.errors import ApiError, RpcError, UserFacingError
from bot.formatters import esc

log = logging.getLogger("bot.handlers")

_PREVIEW = LinkPreviewOptions(is_disabled=True)


async def reply(update: Update, text: str, markup=None) -> None:
    message = update.effective_message
    if message is None:
        return
    if len(text) > 4000:
        text = text[:3900].rstrip() + "\n…"
    await message.reply_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=markup,
        link_preview_options=_PREVIEW,
    )


def explain_error(exc: BaseException) -> str:
    if isinstance(exc, UserFacingError):
        return esc(str(exc))
    if isinstance(exc, RpcError):
        return "Solana RPC error: " + esc(str(exc))
    if isinstance(exc, ApiError):
        log.warning("CoinGecko HTTP %s: %s", exc.status, exc.message)
        if exc.status == 429:
            return "Data source is busy, try again in a moment"
        if exc.status == 404:
            return "CoinGecko has no data for that query."
        return "CoinGecko request failed. Try again shortly."
    return "Something went wrong while building that reply. Try again shortly."


async def _run(update: Update, awaitable) -> None:
    try:
        text = await awaitable
    except (UserFacingError, RpcError, ApiError) as exc:
        text = explain_error(exc)
    except Exception:
        log.exception("command failed")
        text = "Something went wrong while building that reply. Try again shortly."
    await reply(update, text)


def _service(context: ContextTypes.DEFAULT_TYPE):
    return context.application.bot_data["service"]


def _db(context: ContextTypes.DEFAULT_TYPE):
    return context.application.bot_data["db"]


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.menu_handlers import send_main_menu

    await send_main_menu(update, context)


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.menu_handlers import send_main_menu

    await send_main_menu(update, context)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, _service(context).help_text())


async def cmd_price(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(context.args or []).strip()
    if not query:
        await reply(update, "Usage: /price <code>&lt;symbol or mint&gt;</code>\nExample: /price JUP")
        return
    await _run(update, _service(context).price_text(query))


async def cmd_token(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    mint = " ".join(context.args or []).strip()
    if not mint:
        await reply(
            update,
            "Usage: /token <code>&lt;solana mint&gt;</code>\n"
            "Example: /token <code>JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN</code>",
        )
        return
    await _run(update, _service(context).token_text(mint))


async def cmd_trending(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run(update, _service(context).trending_text())


async def cmd_newpools(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _run(update, _service(context).newpools_text())


async def cmd_watch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    chat = update.effective_chat
    if chat is None:
        return
    if len(args) != 2:
        await reply(
            update,
            "Usage: /watch <code>&lt;mint&gt; &lt;percent&gt;</code>\n"
            "Example: /watch <code>JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN</code> 5",
        )
        return
    await _run(update, _service(context).watch_text(_db(context), chat.id, args[0], args[1]))


async def cmd_watches(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat is None:
        return
    await _run(update, _service(context).watches_text(_db(context), chat.id))


async def cmd_unwatch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat is None:
        return
    mint = " ".join(context.args or []).strip()
    if not mint:
        await reply(update, "Usage: /unwatch <code>&lt;mint&gt;</code>")
        return
    await _run(update, _service(context).unwatch_text(_db(context), chat.id, mint))


async def cmd_wallet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    address = " ".join(context.args or []).strip()
    if not address:
        await reply(update, "Usage: /wallet <code>&lt;solana address&gt;</code>")
        return
    await _run(update, _service(context).wallet_text(address))
