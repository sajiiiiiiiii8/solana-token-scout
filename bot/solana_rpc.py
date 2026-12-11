"""Public Solana JSON-RPC reads for SOL and SPL balances. No signing and no private keys."""

import logging
from decimal import Decimal, InvalidOperation

import httpx

from bot.config import Settings
from bot.errors import RpcError

log = logging.getLogger("bot.solana")

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
LAMPORTS = Decimal(1_000_000_000)


class SolanaClient:
    def __init__(self, settings: Settings):
        self._url = settings.solana_rpc_url
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self):
        await self.open()
        return self

    async def __aexit__(self, *_args):
        await self.close()

    async def open(self) -> None:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _rpc(self, method: str, params: list):
        if self._client is None:
            await self.open()
        assert self._client is not None
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        delay = 1.5
        last: Exception | None = None
        for _attempt in range(5):
            try:
                response = await self._client.post(
                    self._url,
                    json=payload,
                    headers={"Content-Type": "application/json", "User-Agent": "SolanaTokenScout/1.0"},
                )
            except httpx.HTTPError as exc:
                last = exc
                await _sleep(delay)
                delay = min(delay * 2, 15)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                retry_after = response.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else delay
                except ValueError:
                    wait = delay
                wait = min(max(wait, 0.5), 20)
                last = RpcError(f"HTTP {response.status_code}")
                log.info("Solana RPC HTTP %s for %s, waiting %.1fs", response.status_code, method, wait)
                await _sleep(wait)
                delay = min(delay * 2, 15)
                continue
            try:
                body = response.json()
            except ValueError as exc:
                raise RpcError("Solana RPC returned invalid JSON") from exc
            if isinstance(body, dict) and body.get("error"):
                err = body["error"]
                message = err.get("message") if isinstance(err, dict) else str(err)
                raise RpcError(message or "RPC error")
            if response.status_code >= 400:
                raise RpcError(f"HTTP {response.status_code}")
            result = body.get("result") if isinstance(body, dict) else None
            if isinstance(result, dict) and "value" in result:
                return result["value"]
            return result
        log.warning("Solana RPC %s failed: %s", method, last)
        raise RpcError("Solana RPC did not respond") from last

    async def balances(self, address: str) -> tuple[Decimal, dict[str, Decimal], list[str]]:
        lamports = await self._rpc("getBalance", [address, {"commitment": "confirmed"}])
        try:
            sol = Decimal(int(lamports or 0)) / LAMPORTS
        except (TypeError, ValueError, ArithmeticError) as exc:
            raise RpcError("Could not read the SOL balance") from exc
        totals: dict[str, Decimal] = {}
        notes: list[str] = []
        for program, label in ((TOKEN_PROGRAM, "SPL"), (TOKEN_2022, "Token-2022")):
            try:
                accounts = await self._rpc(
                    "getTokenAccountsByOwner",
                    [
                        address,
                        {"programId": program},
                        {"encoding": "jsonParsed", "commitment": "confirmed"},
                    ],
                )
            except RpcError as exc:
                notes.append(f"{label} token accounts were not returned: {exc}")
                continue
            if not isinstance(accounts, list):
                continue
            for account in accounts:
                mint, amount = _parsed_amount(account)
                if mint is None or amount is None or amount == 0:
                    continue
                totals[mint] = totals.get(mint, Decimal(0)) + amount
        return sol, totals, notes

    async def recent_signatures(self, address: str, limit: int = 5) -> list[dict]:
        try:
            rows = await self._rpc("getSignaturesForAddress", [address, {"limit": limit}])
        except RpcError as exc:
            log.info("recent signatures unavailable: %s", exc)
            return []
        if not isinstance(rows, list):
            return []
        activity = []
        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue
            activity.append(
                {
                    "signature": row.get("signature"),
                    "block_time": row.get("blockTime"),
                    "err": row.get("err"),
                }
            )
        return activity


def _parsed_amount(account) -> tuple[str | None, Decimal | None]:
    try:
        info = account["account"]["data"]["parsed"]["info"]
        mint = info["mint"]
        ui = info["tokenAmount"].get("uiAmountString")
        if ui is None:
            ui = info["tokenAmount"].get("uiAmount")
        amount = Decimal(str(ui if ui is not None else "0"))
    except (KeyError, TypeError, InvalidOperation, ValueError):
        return None, None
    if not isinstance(mint, str):
        return None, None
    return mint, amount


async def _sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)
