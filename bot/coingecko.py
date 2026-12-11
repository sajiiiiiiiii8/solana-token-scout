"""CoinGecko market data and onchain (GeckoTerminal) reads.

Demo plan calls https://api.coingecko.com/api/v3 with x-cg-demo-api-key.
Pro plan, including an Analyst key, calls https://pro-api.coingecko.com/api/v3
with x-cg-pro-api-key. If a key is set and the selected host returns 401, the
client retries the other plan once and stays on the one that answers.
With no key, the demo host is used and the header is omitted. Onchain routes
that reject keyless calls fall back to the public GeckoTerminal API.
"""

import asyncio
import json
import logging
import time
import urllib.parse

import httpx

from bot.cache import TTLCache
from bot.config import DEMO_BASE, PRO_BASE, Settings
from bot.errors import ApiError, NotFound
from bot.formatters import num
from bot.models import HolderRow, PoolRow, SecurityInfo, TokenSnapshot

log = logging.getLogger("bot.coingecko")

GT_BASE = "https://api.geckoterminal.com/api/v2"
BACKOFF_SCHEDULE = (2.0, 5.0, 10.0)
REQUEST_BUDGET = 20.0
STALE_TTL = 900.0


def backoff_seconds(
    attempt: int,
    retry_after: str | None,
    elapsed: float,
    budget: float = REQUEST_BUDGET,
) -> float | None:
    """Wait for Retry-After when it is at least a second, otherwise 2s, 5s, then 10s.

    Returns None when the request has used its time budget.
    """
    remaining = budget - elapsed
    if remaining <= 0.05:
        return None
    header: float | None = None
    if retry_after:
        try:
            header = float(retry_after)
        except ValueError:
            header = None
    if header is not None and header >= 1:
        wait = min(header, 15.0)
    else:
        wait = BACKOFF_SCHEDULE[min(max(attempt, 0), len(BACKOFF_SCHEDULE) - 1)]
    return min(wait, remaining)


class TokenBucket:
    """Shared queue for the public GeckoTerminal limit of about 5 requests a minute."""

    def __init__(self, per_minute: float = 5, capacity: float = 5):
        self.per_second = per_minute / 60.0
        self.capacity = capacity
        self.tokens = capacity
        self.updated = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, timeout: float = REQUEST_BUDGET) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            async with self._lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.per_second)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return True
                wait = (1 - self.tokens) / self.per_second
            if time.monotonic() + wait > deadline:
                return False
            await asyncio.sleep(min(wait, max(0.0, deadline - time.monotonic())))


GT_BUCKET = TokenBucket()
USER_AGENT = "SolanaTokenScout/1.0 (CoinGecko x Superteam Long Tail; +https://x.com/sajiiiiiiii8)"

COIN_PARAMS = {
    "localization": "false",
    "tickers": "false",
    "market_data": "true",
    "community_data": "false",
    "developer_data": "false",
    "sparkline": "false",
}

_DIST_LABELS = (
    ("top_10", "top 10"),
    ("11_20", "11–20"),
    ("11_30", "11–30"),
    ("21_40", "21–40"),
    ("31_50", "31–50"),
    ("rest", "rest"),
)


class Pace:
    def __init__(self, interval: float):
        self.interval = interval
        self._lock = asyncio.Lock()
        self._next = 0.0

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = self._next - now
            if delay > 0:
                await asyncio.sleep(delay)
                now = time.monotonic()
            self._next = now + self.interval


def cache_key(url: str, params: dict | None) -> str:
    items = tuple(sorted((params or {}).items()))
    return url + "?" + urllib.parse.urlencode(items)


def swap_plan_url(url: str) -> str | None:
    """Map a demo API URL to the pro host, or the other way around."""
    if url.startswith(DEMO_BASE):
        return PRO_BASE + url[len(DEMO_BASE) :]
    if url.startswith(PRO_BASE):
        return DEMO_BASE + url[len(PRO_BASE) :]
    return None


def chunks(items: list[str], size: int):
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except json.JSONDecodeError:
        return (response.text or "")[:200]
    if isinstance(body, dict):
        status = body.get("status")
        if isinstance(status, dict) and status.get("error_message"):
            return str(status["error_message"])[:300]
        errors = body.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                return str(first.get("title") or first.get("detail") or first)[:300]
        if isinstance(body.get("error"), str):
            return str(body["error"])[:300]
    return (response.text or "")[:200]


def parse_token_price_map(payload: dict) -> dict[str, float]:
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data")
    if isinstance(data, dict):
        prices = (data.get("attributes") or {}).get("token_prices")
        if isinstance(prices, dict):
            parsed = {}
            for key, value in prices.items():
                number = num(value)
                if number is not None:
                    parsed[str(key)] = number
            return parsed
    parsed = {}
    for key, value in payload.items():
        if isinstance(value, dict) and "usd" in value:
            number = num(value.get("usd"))
            if number is not None:
                parsed[str(key)] = number
    return parsed


def _included_map(payload: dict) -> dict:
    found = {}
    for item in payload.get("included") or []:
        if isinstance(item, dict) and item.get("id"):
            found[item["id"]] = item
    return found


def _rel_id(resource: dict, name: str) -> str | None:
    data = ((resource.get("relationships") or {}).get(name) or {}).get("data") or {}
    if isinstance(data, dict):
        return data.get("id")
    return None


def _authority(value) -> str:
    if value is None:
        return "unknown"
    text = str(value).strip()
    if text.lower() in {"", "no", "none", "null", "disabled"}:
        return "disabled"
    if text.lower() in {"yes", "true", "enabled"}:
        return "enabled"
    if len(text) > 20:
        return "enabled"
    return text


def _dex_name(pool: dict, included: dict) -> str | None:
    dex_id = _rel_id(pool, "dex")
    item = included.get(dex_id) if dex_id else None
    if isinstance(item, dict):
        name = (item.get("attributes") or {}).get("name")
        if name:
            return str(name)
    if not dex_id:
        return None
    return str(dex_id).replace("-", " ").replace("_", " ")


def parse_pool(pool: dict, included: dict | None = None) -> PoolRow:
    included = included or {}
    attrs = pool.get("attributes") or {}
    change = attrs.get("price_change_percentage") or {}
    volume = attrs.get("volume_usd") or {}
    if not isinstance(change, dict):
        change = {}
    if not isinstance(volume, dict):
        volume = {}
    base = included.get(_rel_id(pool, "base_token") or "")
    base_attrs = base.get("attributes") if isinstance(base, dict) else {}
    if not isinstance(base_attrs, dict):
        base_attrs = {}
    return PoolRow(
        name=str(attrs.get("name") or "pool"),
        address=str(attrs.get("address") or ""),
        price=num(attrs.get("base_token_price_usd") or attrs.get("token_price_usd")),
        change_24h=num(change.get("h24")),
        liquidity=num(attrs.get("reserve_in_usd")),
        volume_24h=num(volume.get("h24")),
        fdv=num(attrs.get("fdv_usd")),
        market_cap=num(attrs.get("market_cap_usd")),
        dex=_dex_name(pool, included),
        created_at=attrs.get("pool_created_at"),
        symbol=(str(base_attrs.get("symbol")).upper() if base_attrs.get("symbol") else None),
        change_1h=num(change.get("h1")),
        base_address=(str(base_attrs.get("address")) if base_attrs.get("address") else None),
    )


def parse_pool_list(payload: dict, limit: int) -> list[PoolRow]:
    included = _included_map(payload)
    rows = []
    for item in (payload.get("data") or [])[:limit]:
        if isinstance(item, dict):
            rows.append(parse_pool(item, included))
    return rows


def parse_token(payload: dict, pool_limit: int = 5) -> TokenSnapshot:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("attributes"), dict):
        raise NotFound("CoinGecko onchain has no Solana token for that mint.")
    attrs = data["attributes"]
    included = _included_map(payload)
    pools: list[PoolRow] = []
    rel = ((data.get("relationships") or {}).get("top_pools") or {}).get("data") or []
    if isinstance(rel, list):
        for ref in rel[:pool_limit]:
            if not isinstance(ref, dict):
                continue
            pool = included.get(ref.get("id"))
            if isinstance(pool, dict):
                pools.append(parse_pool(pool, included))
    volume = attrs.get("volume_usd")
    volume_24h = volume.get("h24") if isinstance(volume, dict) else volume
    symbol = str(attrs.get("symbol") or "").upper() or "?"
    return TokenSnapshot(
        name=str(attrs.get("name") or "Unknown"),
        symbol=symbol,
        address=str(attrs.get("address") or ""),
        price=num(attrs.get("price_usd")),
        fdv=num(attrs.get("fdv_usd")),
        market_cap=num(attrs.get("market_cap_usd")),
        liquidity=num(attrs.get("total_reserve_in_usd")),
        volume_24h=num(volume_24h),
        pools=pools,
        coin_id=attrs.get("coingecko_coin_id") or None,
        total_supply=num(attrs.get("normalized_total_supply")),
        change_24h=pools[0].change_24h if pools else None,
    )


def parse_security(payload: dict | None) -> SecurityInfo | None:
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    attrs = data.get("attributes") or {}
    if not isinstance(attrs, dict) or not attrs:
        return None
    holders = attrs.get("holders") if isinstance(attrs.get("holders"), dict) else {}
    distribution: list[tuple[str, float | None]] = []
    raw = holders.get("distribution_percentage") if isinstance(holders, dict) else None
    if isinstance(raw, dict):
        for key, label in _DIST_LABELS:
            if key in raw:
                distribution.append((label, num(raw.get(key))))
    count = holders.get("count") if isinstance(holders, dict) else None
    holder_count = int(count) if isinstance(count, int) or (isinstance(count, str) and count.isdigit()) else None
    if isinstance(count, float) and count.is_integer():
        holder_count = int(count)
    honeypot = attrs.get("is_honeypot")
    return SecurityInfo(
        gt_score=num(attrs.get("gt_score")),
        gt_verified=bool(attrs.get("gt_verified")),
        mint_authority=_authority(attrs.get("mint_authority")),
        freeze_authority=_authority(attrs.get("freeze_authority")),
        honeypot=None if honeypot is None else str(honeypot),
        holder_count=holder_count,
        distribution=distribution,
    )


def parse_top_holders(payload: dict | None) -> list[HolderRow]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    attrs = data.get("attributes") if isinstance(data, dict) else None
    if not isinstance(attrs, dict):
        return []
    rows = []
    for item in attrs.get("holders") or []:
        if not isinstance(item, dict):
            continue
        rank = item.get("rank")
        rows.append(
            HolderRow(
                rank=int(rank) if isinstance(rank, int) else None,
                address=str(item.get("address") or ""),
                label=item.get("label") or None,
                amount=num(item.get("amount")),
                percentage=num(item.get("percentage")),
                value_usd=num(item.get("value")),
            )
        )
    return rows


def is_solana_coin(coin: dict) -> bool:
    if coin.get("id") == "solana":
        return True
    if coin.get("asset_platform_id") == "solana":
        return True
    solana = (coin.get("platforms") or {}).get("solana")
    return bool(solana and str(solana).strip())


def aggregated_note(coin: dict) -> str | None:
    if coin.get("id") == "solana":
        return None
    platform = coin.get("asset_platform_id")
    if platform in (None, "", "solana"):
        return None
    if (coin.get("platforms") or {}).get("solana"):
        return "Market cap and volume are CoinGecko's aggregated figures for this asset."
    return None


class CoinGeckoClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.cache = TTLCache()
        self._pace = Pace(settings.request_interval)
        self._plan = settings.coingecko_plan
        self._tried_other_plan = False
        self._client: httpx.AsyncClient | None = None
        self._force_geckoterminal = False
        self._holders_blocked = False
        self._inflight: dict[str, asyncio.Task] = {}

    @property
    def api_base(self) -> str:
        if self._plan == "pro":
            return PRO_BASE
        return DEMO_BASE

    async def __aenter__(self):
        await self.open()
        return self

    async def __aexit__(self, *_args):
        await self.close()

    async def open(self) -> None:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(25.0, connect=10.0),
                follow_redirects=True,
            )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self, authed: bool) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if authed and self.settings.coingecko_api_key:
            name = "x-cg-pro-api-key" if self._plan == "pro" else "x-cg-demo-api-key"
            headers[name] = self.settings.coingecko_api_key
        return headers

    async def _request_with_plan_fallback(self, url: str, params: dict | None) -> dict:
        """Honor COINGECKO_PLAN, and if that host rejects the key, try the other plan once."""
        try:
            return await self._request(url, params, authed=True)
        except ApiError as exc:
            if exc.status != 401 or not self.settings.coingecko_api_key or self._tried_other_plan:
                raise
            swapped = swap_plan_url(url)
            if not swapped:
                raise
            previous = self._plan
            self._tried_other_plan = True
            self._plan = "pro" if previous == "demo" else "demo"
            log.info("CoinGecko HTTP 401 on plan %s; retrying as %s", previous, self._plan)
            try:
                return await self._request(swapped, params, authed=True)
            except ApiError:
                self._plan = previous
                raise

    async def _request(self, url: str, params: dict | None, *, authed: bool) -> dict:
        dedup_key = cache_key(url, params) + ("|1" if authed else "|0")
        existing = self._inflight.get(dedup_key)
        if existing is not None:
            return await asyncio.shield(existing)
        task = asyncio.create_task(self._request_once(url, params, authed=authed))
        self._inflight[dedup_key] = task
        try:
            return await task
        finally:
            self._inflight.pop(dedup_key, None)

    async def _request_once(self, url: str, params: dict | None, *, authed: bool) -> dict:
        if self._client is None:
            await self.open()
        assert self._client is not None
        started = time.monotonic()
        attempt = 0
        last: ApiError | None = None
        while True:
            if "geckoterminal.com" in url:
                if not await GT_BUCKET.acquire():
                    raise ApiError(429, "rate limited", url)
            else:
                await self._pace.wait()
            try:
                response = await self._client.get(url, params=params, headers=self._headers(authed))
            except httpx.HTTPError as exc:
                last = ApiError(0, f"network error: {exc.__class__.__name__}", url)
                wait = backoff_seconds(attempt, None, time.monotonic() - started)
                if wait is None:
                    raise last
                await asyncio.sleep(wait)
                attempt += 1
                continue
            if response.status_code == 429 or response.status_code >= 500:
                last = ApiError(response.status_code, _error_message(response) or "rate limited", url)
                wait = backoff_seconds(
                    attempt,
                    response.headers.get("Retry-After"),
                    time.monotonic() - started,
                )
                if wait is None:
                    raise last
                log.info("CoinGecko HTTP %s on attempt %s, waiting %.1fs", response.status_code, attempt + 1, wait)
                await asyncio.sleep(wait)
                attempt += 1
                continue
            if response.status_code >= 400:
                raise ApiError(response.status_code, _error_message(response), url)
            try:
                payload = response.json()
            except json.JSONDecodeError as exc:
                raise ApiError(response.status_code, "invalid JSON", url) from exc
            if not isinstance(payload, dict):
                raise ApiError(response.status_code, "unexpected response", url)
            return payload
        raise last or ApiError(429, "rate limited", url)

    async def get(self, path: str, params: dict | None = None, *, ttl: float = 30) -> dict:
        path = path.lstrip("/")
        url = f"{self.api_base}/{path}"
        key = cache_key(url, params)
        cached = self.cache.get(key)
        if isinstance(cached, dict):
            return cached
        try:
            payload = await self._request_with_plan_fallback(url, params)
        except ApiError:
            stale = self.cache.get_stale(key)
            if isinstance(stale, dict):
                return stale
            raise
        active = cache_key(f"{self.api_base}/{path}", params)
        self.cache.set(active, payload, ttl, stale_ttl=STALE_TTL)
        return payload

    async def get_onchain(
        self,
        path: str,
        params: dict | None = None,
        *,
        optional: bool = False,
        ttl: float = 40,
    ) -> dict | None:
        path = path.lstrip("/")
        gt_ttl = max(ttl, 180)
        if self._force_geckoterminal:
            return await self._get_gt(path, params, optional=optional, ttl=gt_ttl)
        url = f"{self.api_base}/onchain/{path}"
        key = cache_key(url, params)
        cached = self.cache.get(key)
        if isinstance(cached, dict):
            return cached
        try:
            if optional:
                payload = await self._request(url, params, authed=True)
            else:
                payload = await self._request_with_plan_fallback(url, params)
        except ApiError as exc:
            # Keyless api.coingecko.com rejects several onchain routes with 401.
            # GeckoTerminal is the public host CoinGecko documents for those reads.
            if exc.status in (401, 403) or (exc.status == 429 and not self.settings.coingecko_api_key):
                if not self.settings.coingecko_api_key:
                    self._force_geckoterminal = True
                log.info(
                    "onchain route returned HTTP %s; using public GeckoTerminal",
                    exc.status,
                )
                try:
                    return await self._get_gt(path, params, optional=optional, ttl=gt_ttl)
                except ApiError:
                    pass
            stale = self.cache.get_stale(key) or self.cache.get_stale(cache_key(f"{GT_BASE}/{path}", params))
            if isinstance(stale, dict):
                return stale
            if optional:
                return None
            raise
        if payload is None:
            return None
        active = cache_key(f"{self.api_base}/onchain/{path}", params)
        self.cache.set(active, payload, ttl, stale_ttl=STALE_TTL)
        return payload

    async def _get_gt(self, path: str, params: dict | None, *, optional: bool, ttl: float) -> dict | None:
        url = f"{GT_BASE}/{path}"
        key = cache_key(url, params)
        cached = self.cache.get(key)
        if isinstance(cached, dict):
            return cached
        try:
            payload = await self._request(url, params, authed=False)
        except ApiError as exc:
            stale = self.cache.get_stale(key)
            if isinstance(stale, dict):
                return stale
            if optional or exc.status in (401, 403, 404, 429):
                if optional:
                    return None
                if exc.status in (401, 403, 404):
                    return None
            raise
        self.cache.set(key, payload, ttl, stale_ttl=STALE_TTL)
        return payload

    async def trending_pools(self, limit: int = 8) -> list[PoolRow]:
        payload = await self.get_onchain(
            "networks/solana/trending_pools",
            {"include": "base_token,quote_token,dex", "duration": "24h"},
            ttl=45,
        )
        return parse_pool_list(payload or {}, limit)

    async def new_pools(self, limit: int = 8) -> list[PoolRow]:
        payload = await self.get_onchain(
            "networks/solana/new_pools",
            {"include": "base_token,quote_token,dex"},
            ttl=45,
        )
        return parse_pool_list(payload or {}, limit)

    async def fetch_pool(self, address: str) -> PoolRow:
        payload = await self.get_onchain(
            f"networks/solana/pools/{address}",
            {"include": "base_token,quote_token,dex"},
            ttl=40,
        )
        data = (payload or {}).get("data")
        if not isinstance(data, dict):
            raise NotFound("CoinGecko onchain has no Solana pool for that address.")
        return parse_pool(data, _included_map(payload or {}))

    async def fetch_token_pools(self, mint: str) -> list[PoolRow]:
        payload = await self.get_onchain(
            f"networks/solana/tokens/{mint}/pools",
            {"include": "base_token,quote_token,dex"},
            optional=True,
            ttl=40,
        )
        if not payload:
            return []
        return parse_pool_list(payload, 5)

    async def fetch_token(self, mint: str) -> TokenSnapshot:
        payload = await self.get_onchain(
            f"networks/solana/tokens/{mint}",
            {"include": "top_pools"},
            ttl=40,
        )
        if payload is None:
            raise NotFound("CoinGecko onchain has no Solana token for that mint.")
        snapshot = parse_token(payload)
        if not snapshot.address:
            snapshot.address = mint
        return snapshot

    async def fetch_security(self, mint: str) -> SecurityInfo | None:
        payload = await self.get_onchain(
            f"networks/solana/tokens/{mint}/info",
            optional=True,
            ttl=60,
        )
        return parse_security(payload)

    async def fetch_top_holders(self, mint: str) -> list[HolderRow]:
        if self._holders_blocked:
            return []
        try:
            payload = await self.get_onchain(
                f"networks/solana/tokens/{mint}/top_holders",
                {"holders": "5"},
                optional=True,
                ttl=60,
            )
        except Exception:
            log.info("top holders unavailable for %s", mint)
            return []
        if not payload:
            self._holders_blocked = True
            return []
        return parse_top_holders(payload)

    async def token_prices(self, mints: list[str]) -> dict[str, float]:
        found: dict[str, float] = {}
        missing: list[str] = []
        stale: dict[str, float] = {}
        for mint in dict.fromkeys(mints):
            cached = self.cache.get(f"px:{mint}")
            if isinstance(cached, float):
                found[mint] = cached
                continue
            old = self.cache.get_stale(f"px:{mint}")
            if isinstance(old, float):
                stale[mint] = old
            missing.append(mint)
        price_params = {"include_24hr_price_change": "true"}
        unresolved: list[str] = []
        for group in chunks(missing, 30):
            parsed = await self._onchain_price_batch(group, price_params)
            if parsed is None:
                unresolved.extend(group)
                continue
            unresolved.extend(self._take_prices(group, parsed, found))
        if unresolved:
            width = 30 if self.settings.coingecko_api_key else 1
            for group in chunks(unresolved, width):
                try:
                    payload = await self.get(
                        "simple/token_price/solana",
                        {
                            "contract_addresses": ",".join(group),
                            "vs_currencies": "usd",
                            "include_market_cap": "true",
                            "include_24hr_vol": "true",
                            "include_24hr_change": "true",
                        },
                        ttl=120,
                    )
                except ApiError:
                    log.info("simple token price fallback failed for %s mints", len(group))
                    continue
                self._take_prices(group, parse_token_price_map(payload or {}), found)
        for mint, price in stale.items():
            if mint not in found:
                found[mint] = price
        return found

    async def _onchain_price_batch(self, group: list[str], price_params: dict) -> dict[str, float] | None:
        path = "simple/networks/solana/token_price/" + ",".join(group)
        try:
            payload = await self.get_onchain(path, price_params, ttl=120)
        except ApiError as exc:
            if exc.status != 400:
                log.info("batched token price failed for %s mints", len(group))
                return None
            try:
                payload = await self.get_onchain(path, None, ttl=120)
            except ApiError:
                log.info("batched token price failed for %s mints", len(group))
                return None
        return parse_token_price_map(payload or {})

    def _take_prices(self, group: list[str], parsed: dict[str, float], found: dict[str, float]) -> list[str]:
        by_lower = {key.lower(): value for key, value in parsed.items()}
        missing: list[str] = []
        for mint in group:
            price = parsed.get(mint)
            if price is None:
                price = by_lower.get(mint.lower())
            if price is None:
                missing.append(mint)
                continue
            found[mint] = price
            self.cache.set(f"px:{mint}", price, 120, stale_ttl=STALE_TTL)
        return missing

    async def token_metadata(self, mints: list[str]) -> dict[str, tuple[str | None, float | None]]:
        """Best-effort symbol and price from the multi-token endpoint. Empty on failure."""
        found: dict[str, tuple[str | None, float | None]] = {}
        for group in chunks(mints, 25):
            path = "networks/solana/tokens/multi/" + ",".join(group)
            try:
                payload = await self.get_onchain(path, ttl=40)
            except ApiError as exc:
                log.info("token metadata unavailable: %s", exc.message)
                return found
            data = (payload or {}).get("data")
            if isinstance(data, dict):
                data = [data]
            if not isinstance(data, list):
                continue
            for item in data:
                if not isinstance(item, dict):
                    continue
                attrs = item.get("attributes") or {}
                address = attrs.get("address")
                if not address:
                    continue
                symbol = str(attrs.get("symbol") or "").upper() or None
                found[str(address)] = (symbol, num(attrs.get("price_usd")))
        return found
