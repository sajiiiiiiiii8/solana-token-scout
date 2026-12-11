"""Inline menu callbacks and the text message that follows a prompt."""

import logging

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from bot.addresses import is_solana_address
from bot.errors import ApiError, RpcError, UserFacingError
from bot.formatters import esc, help_message, start_message
from bot.handlers import explain_error, reply
from bot.menu import (
    EXPIRED_TEXT,
    MenuStore,
    alert_button_label,
    alerts_markup,
    back_markup,
    busy_markup,
    choice_markup,
    direction_markup,
    main_menu_markup,
    pack,
    pool_list_markup,
    parse_callback,
    prompt_text,
    result_markup,
    unpack,
)

log = logging.getLogger("bot.menu")


def menu_store(context: ContextTypes.DEFAULT_TYPE) -> MenuStore:
    store = context.application.bot_data.get("menu")
    if not isinstance(store, MenuStore):
        store = MenuStore()
        context.application.bot_data["menu"] = store
    return store


async def send_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat is not None:
        menu_store(context).clear(chat.id)
    name = context.application.bot_data["service"].settings.bot_display_name
    await reply(update, start_message(name), main_menu_markup())


async def clear_pending_on_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    chat = update.effective_chat
    if message is None or chat is None or not message.text or not message.text.startswith("/"):
        return
    menu_store(context).clear(chat.id)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return
    try:
        await query.answer()
    except Exception:
        log.debug("callback answer failed", exc_info=True)
    chat = update.effective_chat
    action = parse_callback(query.data)
    if chat is None or action is None:
        await _show(query, EXPIRED_TEXT, back_markup())
        return
    store = menu_store(context)
    store.clear(chat.id)
    try:
        await _dispatch(query, context, chat.id, action)
    except (UserFacingError, RpcError, ApiError) as exc:
        log.warning("menu action failed: %s", exc)
        markup = back_markup()
        if isinstance(exc, ApiError) and exc.status == 429:
            markup = busy_markup(_busy_refresh(action))
        await _show(query, explain_error(exc), markup)
    except Exception:
        log.exception("menu action failed")
        await _show(
            query,
            "Something went wrong while building that reply. Try again shortly.",
            back_markup(),
        )


async def on_menu_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    message = update.effective_message
    if chat is None or message is None or not message.text:
        return
    store = menu_store(context)
    pending = store.take_pending(chat.id)
    payload = store.taken_payload(chat.id)
    db = context.application.bot_data.get("db")
    if pending is not None and db is not None:
        db.take_chat_state(chat.id)
    if pending is None and db is not None:
        saved = db.take_chat_state(chat.id)
        if saved is not None:
            kind, prompt_id, payload = saved
            pending = (kind, prompt_id)
    if pending is None:
        return
    kind, prompt_id = pending
    text = message.text.strip()
    if kind == "alert_price":
        try:
            target = _parse_target(text)
            key = store.remember(chat.id, pack("t", payload, str(target)))
            body = (
                f"<b>🔔 Price Alerts</b>\nTarget <b>{target:g} USD</b> for "
                f"<code>{esc(payload)}</code>.\nChoose when to notify this chat."
            )
            markup = direction_markup(key)
        except (UserFacingError, RpcError, ApiError) as exc:
            body, markup = explain_error(exc), back_markup()
        except Exception:
            log.exception("alert price failed")
            body, markup = (
                "Something went wrong while building that reply. Try again shortly.",
                back_markup(),
            )
        if prompt_id is not None and await _edit_by_id(context, chat.id, prompt_id, body, markup):
            return
        await reply(update, body, markup)
        return
    try:
        body, markup = await _answer_prompt(context, chat.id, kind, text, prompt_id)
    except (UserFacingError, RpcError, ApiError) as exc:
        body, markup = explain_error(exc), back_markup()
    except Exception:
        log.exception("menu text failed")
        body, markup = (
            "Something went wrong while building that reply. Try again shortly.",
            back_markup(),
        )
    if prompt_id is not None and await _edit_by_id(context, chat.id, prompt_id, body, markup):
        return
    await reply(update, body, markup)


async def _dispatch(query, context, chat_id: int, action) -> None:
    service = context.application.bot_data["service"]
    name = service.settings.bot_display_name
    store = menu_store(context)
    if action.kind == "home":
        await _show(query, start_message(name), main_menu_markup())
        return
    if action.kind in {"trend", "refresh_trend"}:
        await _loading(query, context, chat_id)
        text, pools = await service.trending_view()
        await _show(query, text, pool_list_markup(pools, mode="detail", refresh="r:trend"))
        return
    if action.kind in {"new", "refresh_new"}:
        await _loading(query, context, chat_id)
        text, pools = await service.newpools_view()
        await _show(query, text, pool_list_markup(pools, mode="token", refresh="r:new"))
        return
    if action.kind == "pool":
        await _loading(query, context, chat_id)
        await _show(query, await service.pool_text(action.key), back_markup())
        return
    if action.kind == "inspect":
        await _loading(query, context, chat_id)
        await _show(query, await service.token_text(action.key), result_markup("token", store.remember(chat_id, pack("t", action.key, action.key)), offer_alert=True))
        return
    if action.kind == "coin":
        coin_id = store.lookup(chat_id, action.key)
        if not coin_id:
            await _show(query, EXPIRED_TEXT, back_markup())
            return
        await _loading(query, context, chat_id)
        html, mint = await service.price_by_coin_id(coin_id)
        key = store.remember(chat_id, pack("p", coin_id, mint or ""))
        await _show(query, html, result_markup("price", key, offer_alert=bool(mint)))
        return
    if action.kind in {"price", "token", "wallet"}:
        await _ask(query, context, chat_id, action.kind)
        return
    if action.kind == "help":
        await _show(query, help_message(name), back_markup())
        return
    if action.kind == "alerts":
        await _show_alerts(query, context, chat_id)
        return
    if action.kind == "alert_new":
        await _ask(query, context, chat_id, "alert")
        return
    if action.kind == "alert_del":
        context.application.bot_data["db"].delete_id(chat_id, action.watch_id)
        await _show_alerts(query, context, chat_id)
        return
    stored = store.lookup(chat_id, action.key)
    if stored is None:
        await _show(query, EXPIRED_TEXT, back_markup())
        return
    kind, primary, extra = unpack(stored)
    if action.kind == "refresh_price" and kind == "p":
        await _show_price(query, context, chat_id, primary, action.key)
        return
    if action.kind == "refresh_token" and kind == "t":
        await _show_token(query, context, chat_id, primary, action.key)
        return
    if action.kind == "refresh_wallet" and kind == "w":
        await _show_wallet(query, context, chat_id, primary, action.key)
        return
    if action.kind == "alert_dir" and kind == "t":
        target = _parse_target(extra)
        html = await service.create_target_alert(
            context.application.bot_data["db"],
            chat_id,
            primary,
            action.direction,
            target,
        )
        await _show(query, html, alerts_markup(_alert_rows(context, chat_id)))
        return
    if action.kind == "alert_ask" and kind in {"p", "t"}:
        mint = extra or primary
        if not is_solana_address(mint):
            await _show(query, "That token has no Solana mint to watch.", back_markup())
            return
        message_id = query.message.message_id if query.message is not None else None
        store.set_pending(chat_id, "alert_price", message_id, mint)
        _persist_pending(context, chat_id, "alert_price", message_id, mint)
        await _show(
            query,
            (
                "<b>🔔 Price Alerts</b>\n"
                f"Mint <code>{esc(mint)}</code>.\n"
                "Send the target price in USD. Example: <code>0.20</code>"
            ),
            back_markup(),
        )
        return
    if action.kind == "alert_set" and kind in {"p", "t"}:
        mint = extra or primary
        if not is_solana_address(mint):
            await _show(query, "That token has no Solana mint to watch.", back_markup())
            return
        html = await service.watch_text(
            context.application.bot_data["db"],
            chat_id,
            mint,
            str(action.percent),
        )
        await _show(query, html, back_markup())
        return
    await _show(query, EXPIRED_TEXT, back_markup())


async def _answer_prompt(context, chat_id: int, kind: str, text: str, message_id: int | None = None):
    if kind == "price":
        return await _price_payload(context, chat_id, text)
    if kind == "token":
        if not is_solana_address(text):
            raise UserFacingError("Send a Solana mint address.")
        return await _token_payload(context, chat_id, text)
    if kind == "wallet":
        if not is_solana_address(text):
            raise UserFacingError("Send a Solana wallet address.")
        return await _wallet_payload(context, chat_id, text)
    if kind == "alert":
        if not is_solana_address(text):
            raise UserFacingError("Send a Solana mint address.")
        store = menu_store(context)
        store.set_pending(chat_id, "alert_price", message_id, text)
        _persist_pending(context, chat_id, "alert_price", message_id, text)
        body = (
            f"<b>🔔 Price Alerts</b>\nMint <code>{esc(text)}</code>.\n"
            "Send the target price in USD. Example: <code>0.20</code>"
        )
        return body, back_markup()
    raise UserFacingError("Send that request again from the menu.")


async def _price_payload(context, chat_id: int, text: str):
    html, mint, choices = await context.application.bot_data["service"].price_report(text)
    store = menu_store(context)
    if choices:
        pairs = []
        for choice in choices:
            key = store.remember(chat_id, choice.coin_id)
            pairs.append((f"{choice.symbol} · {choice.name}", f"c:{key}"))
        return html, choice_markup(pairs)
    key = store.remember(chat_id, pack("p", text, mint or ""))
    return html, result_markup("price", key, offer_alert=bool(mint))


async def _token_payload(context, chat_id: int, mint: str, key: str | None = None):
    html = await context.application.bot_data["service"].token_text(mint)
    store = menu_store(context)
    if key is None:
        key = store.remember(chat_id, pack("t", mint, mint))
    return html, result_markup("token", key, offer_alert=True)


async def _wallet_payload(context, chat_id: int, address: str, key: str | None = None):
    html = await context.application.bot_data["service"].wallet_text(address)
    store = menu_store(context)
    if key is None:
        key = store.remember(chat_id, pack("w", address))
    return html, result_markup("wallet", key, offer_alert=False)


async def _show_price(query, context, chat_id: int, text: str, key: str) -> None:
    html, mint, choices = await context.application.bot_data["service"].price_report(text)
    if choices:
        await _show(query, html, _choice_markup(context, chat_id, choices))
        return
    menu_store(context).save(chat_id, key, pack("p", text, mint or ""))
    await _show(query, html, result_markup("price", key, offer_alert=bool(mint)))


async def _show_token(query, context, chat_id: int, mint: str, key: str) -> None:
    html, markup = await _token_payload(context, chat_id, mint, key)
    await _show(query, html, markup)


async def _show_wallet(query, context, chat_id: int, address: str, key: str) -> None:
    html, markup = await _wallet_payload(context, chat_id, address, key)
    await _show(query, html, markup)


async def _show_alerts(query, context, chat_id: int) -> None:
    service = context.application.bot_data["service"]
    db = context.application.bot_data["db"]
    watches = db.list_for_chat(chat_id)
    text = await service.watches_text(db, chat_id)
    buttons = [(alert_button_label(watch.symbol, watch.mint), watch.id) for watch in watches]
    await _show(query, text, alerts_markup(buttons))


async def _ask(query, context, chat_id: int, kind: str) -> None:
    message_id = query.message.message_id if query.message is not None else None
    menu_store(context).set_pending(chat_id, kind, message_id, "")
    _persist_pending(context, chat_id, kind, message_id, "")
    await _show(query, prompt_text(kind), back_markup())


async def _loading(query, context, chat_id: int) -> None:
    try:
        await context.bot.send_chat_action(chat_id=chat_id, action="typing")
    except Exception:
        log.debug("typing action failed", exc_info=True)
    await _show(query, "⏳ Loading…", back_markup())


def _persist_pending(context, chat_id: int, kind: str, message_id: int | None, payload: str) -> None:
    db = context.application.bot_data.get("db")
    if db is None:
        return
    try:
        db.save_chat_state(chat_id, kind, message_id, payload)
    except Exception:
        log.debug("could not persist chat state", exc_info=True)


def _parse_target(text: str) -> float:
    raw = text.strip().lstrip("$").replace(",", "")
    try:
        value = float(raw)
    except ValueError as exc:
        raise UserFacingError("Send a target price in USD, for example 0.20.") from exc
    if value <= 0:
        raise UserFacingError("Target price must be greater than 0.")
    return value


def _alert_rows(context, chat_id: int) -> list[tuple[str, int]]:
    db = context.application.bot_data["db"]
    watches = [row for row in db.list_for_chat(chat_id) if getattr(row, "status", "active") == "active"]
    return [(alert_button_label(watch.symbol, watch.mint).removeprefix("❌ "), watch.id) for watch in watches]


def _busy_refresh(action) -> str | None:
    if action.kind in {"trend", "refresh_trend"}:
        return "r:trend"
    if action.kind in {"new", "refresh_new"}:
        return "r:new"
    if action.kind in {"refresh_price", "coin"} and action.key:
        return f"r:price:{action.key}"
    if action.kind in {"refresh_token", "inspect"} and action.key:
        return f"r:token:{action.key}"
    if action.kind == "refresh_wallet" and action.key:
        return f"r:wallet:{action.key}"
    if action.kind == "pool" and action.key:
        data = f"d:{action.key}"
        return data if len(data.encode("utf-8")) <= 64 else None
    return None


def _choice_markup(context, chat_id: int, choices):
    store = menu_store(context)
    pairs = []
    for choice in choices:
        key = store.remember(chat_id, choice.coin_id)
        pairs.append((f"{choice.symbol} · {choice.name}", f"c:{key}"))
    return choice_markup(pairs)


async def _show(query, text: str, markup) -> None:
    text = _clip(text)
    try:
        await query.edit_message_text(
            text,
            parse_mode="HTML",
            reply_markup=markup,
            link_preview_options=reply_preview(),
        )
    except BadRequest as exc:
        if "not modified" in str(exc).lower():
            return
        log.warning("could not edit the menu message: %s", exc)
        if query.message is not None:
            await query.message.reply_text(
                text,
                parse_mode="HTML",
                reply_markup=markup,
                link_preview_options=reply_preview(),
            )


async def _edit_by_id(context, chat_id: int, message_id: int, text: str, markup) -> bool:
    try:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=_clip(text),
            parse_mode="HTML",
            reply_markup=markup,
            link_preview_options=reply_preview(),
        )
        return True
    except BadRequest as exc:
        if "not modified" in str(exc).lower():
            return True
        log.info("could not edit prompt %s: %s", message_id, exc)
        return False


def reply_preview():
    from bot.handlers import _PREVIEW

    return _PREVIEW


def _clip(text: str) -> str:
    if len(text) <= 4000:
        return text
    return text[:3900].rstrip() + "\n…"

