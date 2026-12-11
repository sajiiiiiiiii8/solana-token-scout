"""Commands shared by Telegram handlers and the CLI demo."""

import logging

from bot.addresses import WRAPPED_SOL_MINT, is_solana_address
from bot.alerts import evaluate_watches
from bot.coingecko import (
    COIN_PARAMS,
    aggregated_note,
    is_solana_coin,
)
from bot.config import Settings
from bot.errors import ApiError, NotFound, UserFacingError
from bot.formatters import (
    esc,
    format_choices,
    format_pool_detail,
    format_pool_list,
    format_price_quote,
    format_token,
    format_wallet,
    format_watch_list,
    format_watch_saved,
    help_message,
    num,
    start_message,
)
from bot.models import PriceChoice, PriceQuote
from bot.storage import WatchStore

log = logging.getLogger("bot.service")

POOL_LIMIT = 8
WALLET_TOKEN_CAP = 25


class MarketService:
    def __init__(self, cg, rpc, settings: Settings):
        self.cg = cg
        self.rpc = rpc
        self.settings = settings

    def start_text(self) -> str:
        return start_message(self.settings.bot_display_name)

    def help_text(self) -> str:
        return help_message(self.settings.bot_display_name)

    async def price_text(self, query: str) -> str:
        html, _mint, choices = await self.price_report(query)
        if choices:
            return format_choices(query, choices)
        return html

    async def price_report(self, query: str) -> tuple[str, str | None, list[PriceChoice]]:
        cleaned = query.strip()
        if cleaned.startswith("$"):
            cleaned = cleaned[1:].strip()
        if not cleaned:
            raise UserFacingError("Usage: /price <symbol or mint>")
        if is_solana_address(cleaned):
            quote = await self._price_by_mint(cleaned)
            return format_price_quote(quote), quote.mint, []
        matches = await self._solana_matches(cleaned)
        if len(matches) == 1:
            quote = matches[0][0]
            return format_price_quote(quote), quote.mint, []
        choices = [
            PriceChoice(quote.coin_id or "", quote.name, quote.symbol, rank)
            for quote, rank in matches
            if quote.coin_id
        ]
        return format_choices(cleaned, choices), None, choices

    async def price_by_coin_id(self, coin_id: str) -> tuple[str, str | None]:
        detail = await self.cg.get(f"coins/{coin_id}", COIN_PARAMS, ttl=30)
        if not is_solana_coin(detail):
            raise NotFound("That CoinGecko asset is not listed on Solana.")
        quote = _quote_from_coin(detail, aggregated_note(detail))
        return format_price_quote(quote), quote.mint

    async def pool_text(self, address: str) -> str:
        if not is_solana_address(address):
            raise UserFacingError("That pool address is not a Solana address.")
        pool = await self.cg.fetch_pool(address)
        return format_pool_detail(pool, _source_note(self.cg))

    async def create_target_alert(
        self,
        db: WatchStore,
        chat_id: int,
        mint: str,
        direction: str,
        target_price: float,
    ) -> str:
        if direction not in {"above", "below"}:
            raise UserFacingError("Choose Above or Below.")
        if target_price <= 0:
            raise UserFacingError("Target price must be greater than 0.")
        mint = mint.strip()
        if not is_solana_address(mint):
            raise UserFacingError("Send a Solana mint address.")
        cap = self.settings.max_alerts
        existing = db.get(chat_id, mint)
        if (existing is None or getattr(existing, "status", "active") != "active") and db.count_active(chat_id) >= cap:
            raise UserFacingError(f"This chat already has {cap} active alerts. Remove one first.")
        snapshot = await self.cg.fetch_token(mint)
        db.add_target(chat_id, mint, snapshot.symbol, direction, target_price)
        saved = (
            f"Saved: {esc(snapshot.symbol)} {direction} {target_price:g} USD. "
            "It fires once, then stops."
        )
        listing = format_watch_list(db.list_for_chat(chat_id), self.settings.bot_display_name)
        return saved + "\n\n" + listing

    async def token_text(self, mint: str) -> str:
        mint = mint.strip()
        if not is_solana_address(mint):
            raise UserFacingError("Usage: /token <solana mint address>")
        snapshot = await self.cg.fetch_token(mint)
        if not snapshot.pools:
            try:
                extra_pools = await self.cg.fetch_token_pools(mint)
            except Exception:
                extra_pools = []
            if extra_pools:
                snapshot.pools = extra_pools
                if snapshot.change_24h is None:
                    snapshot.change_24h = extra_pools[0].change_24h
        if snapshot.coin_id:
            try:
                coin = await self.cg.get(f"coins/{snapshot.coin_id}", COIN_PARAMS, ttl=180)
                market = coin.get("market_data") or {}
                snapshot.circulating_supply = num(market.get("circulating_supply"))
                snapshot.change_7d = num(market.get("price_change_percentage_7d"))
                if snapshot.change_24h is None:
                    snapshot.change_24h = num(market.get("price_change_percentage_24h"))
                if snapshot.total_supply is None:
                    snapshot.total_supply = num(market.get("total_supply"))
            except Exception:
                log.info("coin detail unavailable for %s", snapshot.coin_id)
        try:
            security = await self.cg.fetch_security(mint)
        except Exception:
            security = None
        holders: list = []
        if security is None or security.holder_count is None:
            try:
                holders = await self.cg.fetch_top_holders(mint)
            except Exception:
                holders = []
        return format_token(snapshot, security, holders)

    async def trending_view(self) -> tuple[str, list]:
        pools = await self.cg.trending_pools(POOL_LIMIT)
        return format_pool_list("🔥 Trending Pools", pools, show_created=False, note=_source_note(self.cg)), pools

    async def newpools_view(self) -> tuple[str, list]:
        pools = await self.cg.new_pools(POOL_LIMIT)
        return (
            format_pool_list(
                "🆕 New Pools",
                pools,
                show_created=True,
                unvetted=True,
                note=_source_note(self.cg),
            ),
            pools,
        )

    async def trending_text(self) -> str:
        text, _pools = await self.trending_view()
        return text

    async def newpools_text(self) -> str:
        text, _pools = await self.newpools_view()
        return text

    async def wallet_text(self, address: str) -> str:
        address = address.strip()
        if not is_solana_address(address):
            raise UserFacingError("Usage: /wallet <solana address>")
        sol, totals, notes = await self.rpc.balances(address)
        ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
        shown = ranked[:WALLET_TOKEN_CAP]
        hidden = max(0, len(ranked) - len(shown))
        mints = [mint for mint, _amount in shown]
        # One onchain simple-price read covers native SOL (via wrapped SOL) and SPL mints.
        price_mints = list(dict.fromkeys([WRAPPED_SOL_MINT, *mints]))
        try:
            prices = await self.cg.token_prices(price_mints)
        except Exception:
            prices = {}
            notes.append("Token prices were not available. Unpriced amounts are marked Not available.")
        sol_price = prices.get(WRAPPED_SOL_MINT)
        if sol > 0 and sol_price is None:
            notes.append("The SOL price was Not available.")
        meta: dict[str, tuple[str | None, float | None]] = {}
        if mints:
            try:
                meta = await self.cg.token_metadata(mints)
            except Exception:
                meta = {}
        rows = []
        for mint, amount in shown:
            symbol = meta.get(mint, (None, None))[0]
            if mint == WRAPPED_SOL_MINT:
                symbol = "wSOL"
            price = prices.get(mint)
            usd = float(amount) * price if price is not None else None
            rows.append({"mint": mint, "symbol": symbol, "amount": amount, "usd": usd})
        rows.sort(key=lambda row: (row["usd"] is None, -(row["usd"] or 0)))
        try:
            signatures = await self.rpc.recent_signatures(address, 5)
        except RpcError as exc:
            signatures = []
            notes.append(f"Recent activity was not available: {exc}")
        return format_wallet(address, sol, sol_price, rows, hidden, notes, signatures)

    async def watch_text(self, db: WatchStore, chat_id: int, mint: str, percent: str) -> str:
        mint = mint.strip()
        if not is_solana_address(mint):
            raise UserFacingError("Usage: /watch <mint> <percent>")
        threshold = _parse_percent(percent)
        snapshot = await self.cg.fetch_token(mint)
        anchor = snapshot.price if snapshot.price and snapshot.price > 0 else None
        db.upsert(chat_id, mint, threshold, snapshot.symbol, anchor)
        return format_watch_saved(
            self.settings.bot_display_name,
            snapshot.symbol,
            mint,
            threshold,
            anchor,
        )

    async def watches_text(self, db: WatchStore, chat_id: int) -> str:
        return format_watch_list(db.list_for_chat(chat_id), self.settings.bot_display_name)

    async def unwatch_text(self, db: WatchStore, chat_id: int, mint: str) -> str:
        mint = mint.strip()
        if not is_solana_address(mint):
            raise UserFacingError("Usage: /unwatch <mint>")
        if not db.delete(chat_id, mint):
            raise UserFacingError("No alert for that mint in this chat.")
        return f"Removed the alert for <code>{esc(mint)}</code>."

    async def check_once(self, db: WatchStore) -> list[tuple[int, str]]:
        watches = db.all_watches()
        if not watches:
            return []
        mints = list(dict.fromkeys(watch.mint for watch in watches))
        prices = await self.cg.token_prices(mints)
        decisions = evaluate_watches(watches, prices, self.settings.bot_display_name)
        messages: list[tuple[int, str]] = []
        for decision in decisions:
            if decision.consume:
                db.mark_triggered(decision.watch_id)
                if decision.message:
                    messages.append((decision.chat_id, decision.message))
                continue
            if decision.message is None:
                db.set_anchor(decision.watch_id, decision.price)
            else:
                db.mark_alert(decision.watch_id, decision.price)
                messages.append((decision.chat_id, decision.message))
        return messages

    async def _price_by_mint(self, mint: str) -> PriceQuote:
        try:
            coin = await self.cg.get(f"coins/solana/contract/{mint}", COIN_PARAMS, ttl=30)
        except ApiError as exc:
            if exc.status != 404:
                raise
            coin = None
        if isinstance(coin, dict) and coin.get("id"):
            return _quote_from_coin(coin, aggregated_note(coin))
        simple = await self._simple_token_price(mint)
        try:
            snapshot = await self.cg.fetch_token(mint)
        except (ApiError, NotFound):
            if simple is None:
                raise
            snapshot = None
        if simple is None and snapshot is None:
            raise NotFound("No CoinGecko price for that Solana mint.")
        row = simple or {}
        return PriceQuote(
            name=snapshot.name if snapshot else "Solana token",
            symbol=snapshot.symbol if snapshot else "?",
            price=num(row.get("usd")) if row else (snapshot.price if snapshot else None),
            change_24h=num(row.get("usd_24h_change")) if row else None,
            market_cap=num(row.get("usd_market_cap")) if row else (snapshot.market_cap if snapshot else None),
            volume=num(row.get("usd_24h_vol")) if row else (snapshot.volume_24h if snapshot else None),
            mint=mint,
            coin_id=snapshot.coin_id if snapshot else None,
            note=None
            if row and snapshot and snapshot.coin_id
            else (
                "Figures include CoinGecko simple token price data."
                if row
                else "This mint has no CoinGecko asset listing. Figures are from CoinGecko onchain data."
            ),
        )

    async def _simple_token_price(self, mint: str) -> dict | None:
        try:
            payload = await self.cg.get(
                "simple/token_price/solana",
                {
                    "contract_addresses": mint,
                    "vs_currencies": "usd",
                    "include_market_cap": "true",
                    "include_24hr_vol": "true",
                    "include_24hr_change": "true",
                },
                ttl=20,
            )
        except ApiError as exc:
            if exc.status == 404:
                return None
            raise
        if not isinstance(payload, dict):
            return None
        for key, value in payload.items():
            if key.lower() == mint.lower() and isinstance(value, dict):
                return value
        return None

    async def _solana_matches(self, query: str) -> list[tuple[PriceQuote, int | None]]:
        payload = await self.cg.get("search", {"query": query}, ttl=180)
        coins = [coin for coin in (payload.get("coins") or []) if isinstance(coin, dict)]
        if " " not in query and len(query) <= 15:
            exact = [coin for coin in coins if str(coin.get("symbol") or "").upper() == query.upper()]
            if exact:
                coins = exact
        coins.sort(key=lambda coin: coin.get("market_cap_rank") or 1_000_000)
        found: list[tuple[PriceQuote, int | None]] = []
        misses: list[str] = []
        for coin in coins[:4]:
            coin_id = coin.get("id")
            if not coin_id:
                continue
            detail = await self.cg.get(f"coins/{coin_id}", COIN_PARAMS, ttl=30)
            if is_solana_coin(detail):
                rank = coin.get("market_cap_rank")
                found.append((_quote_from_coin(detail, aggregated_note(detail)), rank if isinstance(rank, int) else None))
            else:
                misses.append(str(detail.get("symbol") or coin_id))
        if found:
            return found
        extra = ""
        if misses:
            extra = " Nearby results were not Solana assets (" + ", ".join(misses) + ")."
        raise NotFound(f"No Solana market on CoinGecko for {query}.{extra} Try a mint address.")


def _source_note(cg) -> str | None:
    if getattr(cg, "_force_geckoterminal", False):
        return "Source: public GeckoTerminal API. CoinGecko onchain refused a keyless request."
    return None


def _quote_from_coin(coin: dict, note: str | None) -> PriceQuote:
    market = coin.get("market_data") or {}
    platforms = coin.get("platforms") or {}
    mint = platforms.get("solana") or coin.get("contract_address")
    if isinstance(mint, str):
        mint = mint.strip() or None
    else:
        mint = None
    return PriceQuote(
        name=str(coin.get("name") or "Unknown"),
        symbol=str(coin.get("symbol") or "").upper() or "?",
        price=num((market.get("current_price") or {}).get("usd")),
        change_24h=num(market.get("price_change_percentage_24h")),
        market_cap=num((market.get("market_cap") or {}).get("usd")),
        volume=num((market.get("total_volume") or {}).get("usd")),
        mint=mint,
        coin_id=coin.get("id"),
        note=note,
        last_updated=coin.get("last_updated"),
    )


def _parse_percent(text: str) -> float:
    raw = text.strip().rstrip("%").strip()
    try:
        value = float(raw)
    except ValueError as exc:
        raise UserFacingError("Percent must be a number, for example 5.") from exc
    if value <= 0 or value > 500:
        raise UserFacingError("Percent must be greater than 0 and at most 500.")
    return value

