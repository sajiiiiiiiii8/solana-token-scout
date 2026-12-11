"""Live smoke checks against CoinGecko, GeckoTerminal, and Solana RPC.

Does not start Telegram polling. Exit 1 if a required read fails.
"""

import asyncio
import sys

from bot.coingecko import CoinGeckoClient
from bot.config import load_settings
from bot.service import MarketService
from bot.solana_rpc import SolanaClient

JUP = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
WALLET = "vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg"


async def main() -> int:
    settings = load_settings({})
    failures = 0
    async with CoinGeckoClient(settings) as cg, SolanaClient(settings) as rpc:
        service = MarketService(cg, rpc, settings)
        pool_address = None
        try:
            text, pools = await service.trending_view()
            print(f"\n===== trending =====\n{text}")
            if pools and pools[0].address:
                pool_address = pools[0].address
            else:
                failures += 1
                print("FAIL trending: no pool address", file=sys.stderr)
        except Exception as exc:
            failures += 1
            print(f"FAIL trending: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        for name, awaitable in (
            ("newpools", service.newpools_text()),
            ("price", service.price_text("JUP")),
            ("token", service.token_text(JUP)),
            ("wallet", service.wallet_text(WALLET)),
        ):
            try:
                print(f"\n===== {name} =====\n{await awaitable}")
            except Exception as exc:
                failures += 1
                print(f"FAIL {name}: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        if pool_address:
            try:
                print(f"\n===== pool {pool_address} =====\n{await service.pool_text(pool_address)}")
            except Exception as exc:
                failures += 1
                print(f"FAIL pool: {exc.__class__.__name__}: {exc}", file=sys.stderr)
    print(f"\nfailures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
