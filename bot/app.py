"""Telegram bot process. Price alerts run on the job queue."""

import logging

from telegram import BotCommand, LinkPreviewOptions, Update
from telegram.error import Forbidden
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from bot.branding import HACKATHON_CREDIT, OWNER_HANDLE
from bot.coingecko import CoinGeckoClient
from bot.config import Settings, load_settings
from bot.health import HealthServer, listen_port, serve_health
from bot.handlers import (
    cmd_help,
    cmd_menu,
    cmd_newpools,
    cmd_price,
    cmd_start,
    cmd_token,
    cmd_trending,
    cmd_unwatch,
    cmd_wallet,
    cmd_watch,
    cmd_watches,
)
from bot.menu import MenuStore
from bot.menu_handlers import clear_pending_on_command, on_callback, on_menu_text
from bot.service import MarketService
from bot.solana_rpc import SolanaClient
from bot.storage import WatchStore

log = logging.getLogger("bot")

# callback_query is required so inline menu buttons reach the handlers.
ALLOWED_UPDATES = ["message", "callback_query"]

COMMANDS = (
    ("start", cmd_start),
    ("menu", cmd_menu),
    ("help", cmd_help),
    ("price", cmd_price),
    ("token", cmd_token),
    ("trending", cmd_trending),
    ("newpools", cmd_newpools),
    ("watch", cmd_watch),
    ("watches", cmd_watches),
    ("unwatch", cmd_unwatch),
    ("wallet", cmd_wallet),
)


async def post_init(application: Application) -> None:
    settings: Settings = application.bot_data["settings"]
    cg = CoinGeckoClient(settings)
    rpc = SolanaClient(settings)
    await cg.open()
    await rpc.open()
    application.bot_data["cg"] = cg
    application.bot_data["rpc"] = rpc
    application.bot_data["service"] = MarketService(cg, rpc, settings)
    application.bot_data["db"] = WatchStore(settings.watch_db_path)
    application.bot_data["watch_running"] = False
    if application.job_queue is None:
        log.error("Job queue is missing. Install python-telegram-bot[job-queue] so /watch can run.")
    else:
        application.job_queue.run_repeating(
            check_watches,
            interval=settings.watch_poll_seconds,
            first=10,
            name="price-watches",
        )
    await _advertise(application, settings)


async def post_shutdown(application: Application) -> None:
    cg = application.bot_data.get("cg")
    rpc = application.bot_data.get("rpc")
    db = application.bot_data.get("db")
    if cg is not None:
        await cg.close()
    if rpc is not None:
        await rpc.close()
    if db is not None:
        db.close()


async def check_watches(context: ContextTypes.DEFAULT_TYPE) -> None:
    application = context.application
    if application.bot_data.get("watch_running"):
        return
    application.bot_data["watch_running"] = True
    try:
        service: MarketService = application.bot_data["service"]
        db: WatchStore = application.bot_data["db"]
        messages = await service.check_once(db)
        for chat_id, text in messages:
            try:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode="HTML",
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
            except Forbidden:
                log.info("chat %s blocked the bot; removing its alerts", chat_id)
                db.delete_chat(chat_id)
            except Exception:
                log.exception("failed to deliver an alert to chat %s", chat_id)
    except Exception:
        log.exception("price watch poll failed")
    finally:
        application.bot_data["watch_running"] = False


async def _advertise(application: Application, settings: Settings) -> None:
    menu = [
        BotCommand("start", "Open the button menu"),
        BotCommand("menu", "Open the button menu"),
        BotCommand("help", "Commands and disclaimer"),
        BotCommand("price", "Price, 24h change, market cap, volume"),
        BotCommand("token", "Onchain token info for a Solana mint"),
        BotCommand("trending", "Trending Solana pools"),
        BotCommand("newpools", "Newest Solana pools"),
        BotCommand("watch", "Alert when a mint moves by a percent"),
        BotCommand("watches", "List price alerts in this chat"),
        BotCommand("unwatch", "Remove a price alert"),
        BotCommand("wallet", "SOL and token balances valued in USD"),
    ]
    try:
        await application.bot.set_my_commands(menu)
    except Exception:
        log.warning("could not register the command menu", exc_info=True)
    short = f"Built by {OWNER_HANDLE}. CoinGecko data for Solana."
    description = (
        f"{settings.bot_display_name}. {HACKATHON_CREDIT}. "
        "Prices, onchain tokens, trending pools, alerts, and wallet balances. "
        "Not financial advice."
    )
    current = await _current_bot_name(application)
    if not profile_needs_update(current, settings.bot_display_name):
        if current is None:
            log.info("bot name was not read; skipping profile update")
        else:
            log.info("bot name already matches; skipping profile update")
        return
    await _try_call(application, "set_my_name", settings.bot_display_name)
    await _try_call(application, "set_my_short_description", short[:120])
    await _try_call(application, "set_my_description", description[:512])


def profile_needs_update(current: str | None, desired: str) -> bool:
    """Write the Telegram profile only when getMyName returned a different name."""
    return current is not None and current != desired


async def _current_bot_name(application: Application) -> str | None:
    getter = getattr(application.bot, "get_my_name", None)
    if getter is None:
        return None
    try:
        result = await getter()
    except Exception:
        log.warning("could not read the bot name; skipping profile update", exc_info=True)
        return None
    name = getattr(result, "name", result)
    if isinstance(name, str):
        return name
    return None


async def _try_call(application: Application, method: str, value: str) -> None:
    func = getattr(application.bot, method, None)
    if func is None:
        return
    try:
        await func(value)
    except TypeError:
        try:
            await func(name=value)
        except Exception:
            log.warning("could not call %s", method, exc_info=True)
    except Exception:
        log.warning("could not call %s", method, exc_info=True)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("update failed", exc_info=context.error)


def build_application(settings: Settings) -> Application:
    if not settings.telegram_token:
        raise ValueError("TELEGRAM_BOT_TOKEN is not set")
    application = (
        Application.builder()
        .token(settings.telegram_token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    application.bot_data["settings"] = settings
    application.bot_data["menu"] = MenuStore()
    application.add_handler(
        TypeHandler(Update, clear_pending_on_command, block=False),
        group=-1,
    )
    for name, callback in COMMANDS:
        application.add_handler(CommandHandler(name, callback))
    application.add_handler(CallbackQueryHandler(on_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_menu_text))
    application.add_error_handler(on_error)
    return application


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        settings = load_settings()
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    if not settings.telegram_token:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN is not set. Copy .env.example to .env and add the token from @BotFather.\n"
            "Preview commands without Telegram: python -m bot.demo help"
        )
    try:
        health = start_health_server()
    except (OSError, ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
    log.info("starting %s", settings.bot_display_name)
    try:
        build_application(settings).run_polling(allowed_updates=ALLOWED_UPDATES)
    finally:
        if health is not None:
            health.close()


def start_health_server() -> HealthServer | None:
    """Listen on 0.0.0.0:$PORT when PORT is set. Otherwise bind nothing."""
    port = listen_port()
    if port is None:
        return None
    return serve_health(port)
