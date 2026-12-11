"""Print the same command output as the Telegram bot, without a bot token.

Examples:
    python -m bot.demo trending
    python -m bot.demo newpools
    python -m bot.demo token So11111111111111111111111111111111111111112
    python -m bot.demo price JUP
    python -m bot.demo wallet <address>
"""

import argparse
import asyncio
import logging
import sys

from bot.coingecko import CoinGeckoClient
from bot.config import load_settings
from bot.errors import ApiError, NotFound, RpcError, UserFacingError
from bot.formatters import html_to_text
from bot.service import MarketService
from bot.solana_rpc import SolanaClient
from bot.storage import WatchStore


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bot.demo",
        description="Run Solana Token Scout commands and print the chat text.",
    )
    parser.add_argument(
        "--html",
        action="store_true",
        help="Print Telegram HTML instead of the plain-text rendering.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("start", help="Show the /start message")
    sub.add_parser("help", help="Show the /help message")
    sub.add_parser("trending", help="Trending Solana pools")
    sub.add_parser("newpools", help="Newest Solana pools")
    token = sub.add_parser("token", help="Onchain token info for a Solana mint")
    token.add_argument("mint")
    price = sub.add_parser("price", help="CoinGecko price for a symbol or mint")
    price.add_argument("query")
    wallet = sub.add_parser("wallet", help="SOL and SPL balances valued in USD")
    wallet.add_argument("address")
    watch = sub.add_parser("watch", help="Save a price alert and print the confirmation")
    watch.add_argument("mint")
    watch.add_argument("percent")
    return parser


async def _render(args: argparse.Namespace) -> str:
    settings = load_settings()
    async with CoinGeckoClient(settings) as cg, SolanaClient(settings) as rpc:
        service = MarketService(cg, rpc, settings)
        command = args.command
        if command == "start":
            return service.start_text()
        if command == "help":
            return service.help_text()
        if command == "trending":
            return await service.trending_text()
        if command == "newpools":
            return await service.newpools_text()
        if command == "token":
            return await service.token_text(args.mint)
        if command == "price":
            return await service.price_text(args.query)
        if command == "wallet":
            return await service.wallet_text(args.address)
        if command == "watch":
            db = WatchStore(settings.watch_db_path)
            try:
                return await service.watch_text(db, 0, args.mint, args.percent)
            finally:
                db.close()
        raise UserFacingError(f"Unknown demo command: {command}")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = _parser().parse_args(argv)
    try:
        html = asyncio.run(_render(args))
    except (UserFacingError, NotFound, RpcError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except ApiError as exc:
        print(f"CoinGecko request failed (HTTP {exc.status}): {exc.message}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    sys.stdout.write(html if args.html else html_to_text(html))
    if not (html if args.html else html_to_text(html)).endswith("\n"):
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
