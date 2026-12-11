import tempfile
import unittest
from decimal import Decimal

import httpx

from bot.addresses import WRAPPED_SOL_MINT, is_solana_address
from bot.alerts import evaluate_watches, should_alert, target_hit
from bot.branding import DATA_ATTRIBUTION, DISCLAIMER, HACKATHON_CREDIT
from bot.coingecko import backoff_seconds, parse_pool_list, parse_token_price_map, swap_plan_url
from bot.coingecko import CoinGeckoClient
from bot.config import load_settings
from bot.errors import ApiError
from bot.formatters import format_usd, format_wallet, help_message, html_to_text, start_message
from bot.models import Watch
from bot.service import _parse_percent
from bot.storage import WatchStore

JUP = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"


class AddressTests(unittest.TestCase):
    def test_known_mints(self):
        self.assertTrue(is_solana_address(WRAPPED_SOL_MINT))
        self.assertTrue(is_solana_address(JUP))

    def test_rejects_symbols_and_hex(self):
        self.assertFalse(is_solana_address("SOL"))
        self.assertFalse(is_solana_address("JUP"))
        self.assertFalse(is_solana_address("0x" + "ab" * 20))
        self.assertFalse(is_solana_address(""))


class BackoffTests(unittest.TestCase):
    def test_schedule_and_retry_after(self):
        self.assertEqual(backoff_seconds(0, None, 0), 2.0)
        self.assertEqual(backoff_seconds(1, "0", 0), 5.0)
        self.assertEqual(backoff_seconds(2, None, 0), 10.0)
        self.assertEqual(backoff_seconds(0, "8", 0), 8.0)
        self.assertIsNone(backoff_seconds(0, "2", 20))
        self.assertLessEqual(backoff_seconds(0, "30", 0), 15.0)


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        settings = load_settings({})
        self.assertEqual(settings.bot_display_name, "Solana Token Scout")
        self.assertEqual(settings.coingecko_plan, "demo")
        self.assertEqual(settings.cg_base, "https://api.coingecko.com/api/v3")
        self.assertEqual(settings.cg_key_header, {})
        self.assertEqual(settings.solana_rpc_url, "https://api.mainnet-beta.solana.com")

    def test_pro_analyst_header(self):
        settings = load_settings({"COINGECKO_PLAN": "pro", "COINGECKO_API_KEY": "analyst-key"})
        self.assertEqual(settings.cg_base, "https://pro-api.coingecko.com/api/v3")
        self.assertEqual(settings.cg_key_header, {"x-cg-pro-api-key": "analyst-key"})

    def test_demo_header(self):
        settings = load_settings({"COINGECKO_PLAN": "demo", "COINGECKO_API_KEY": "demo-key"})
        self.assertEqual(settings.cg_key_header, {"x-cg-demo-api-key": "demo-key"})

    def test_bad_plan(self):
        with self.assertRaises(ValueError):
            load_settings({"COINGECKO_PLAN": "free"})


class BrandingTests(unittest.TestCase):
    def test_credit_is_the_last_line(self):
        self.assertEqual(
            HACKATHON_CREDIT,
            "Built by sajiiiiiiii8 for the CoinGecko × Superteam Long Tail hackathon",
        )
        linked = (
            'Built by <a href="https://x.com/sajiiiiiiii8">sajiiiiiiii8</a> '
            "for the CoinGecko × Superteam Long Tail hackathon"
        )
        for message in (
            start_message("Solana Token Scout"),
            help_message("Solana Token Scout"),
        ):
            lines = message.splitlines()
            self.assertTrue(lines[0].startswith("<b>"))
            self.assertIn("Solana Token Scout", lines[0])
            self.assertEqual(lines[-2], "")
            self.assertIn("Data by CoinGecko API", lines[-3])
            self.assertEqual(lines[-1], linked)
            self.assertNotIn("Built by Sajad", message)

    def test_attribution_and_disclaimer(self):
        self.assertEqual(DATA_ATTRIBUTION, "Data by CoinGecko API")
        help_text = html_to_text(help_message("Solana Token Scout"))
        self.assertIn("Data by CoinGecko API", help_text)
        self.assertNotIn("Data: CoinGecko API", help_text)
        self.assertIn("Not financial advice", help_text)
        self.assertIn("does not predict prices", help_text)
        self.assertIn(DISCLAIMER, help_text)
        self.assertIn("onchain token prices", help_text)
        self.assertIn("Solana RPC", help_text)

    def test_wallet_footer(self):
        text = html_to_text(
            format_wallet(
                WRAPPED_SOL_MINT,
                Decimal("1.5"),
                100.0,
                [{"mint": JUP, "symbol": "JUP", "amount": Decimal("10"), "usd": 2.0}],
                0,
                [],
            )
        )
        self.assertIn("Market data powered by CoinGecko API.", text)
        self.assertIn("Solana RPC", text)
        self.assertIn("onchain token prices", text)
        self.assertIn("JUP", text)
        self.assertIn("$150.00", text)


class FormatTests(unittest.TestCase):
    def test_compact_large_reserve(self):
        raw = "15667265897.5866930486051761201707063"
        self.assertEqual(format_usd(raw), "$15.67B")

    def test_percent_bounds(self):
        self.assertEqual(_parse_percent("5%"), 5.0)
        with self.assertRaises(Exception):
            _parse_percent("0")
        with self.assertRaises(Exception):
            _parse_percent("nope")


class PriceMapTests(unittest.TestCase):
    def test_recorded_pool_and_price_payloads(self):
        jup = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
        price = {
            "data": {
                "attributes": {
                    "token_prices": {jup: "0.194167665101396"},
                    "h24_price_change_percentage": {jup: "-6.07"},
                }
            }
        }
        self.assertAlmostEqual(parse_token_price_map(price)[jup], 0.194167665101396)
        pools = parse_pool_list(
            {
                "data": [
                    {
                        "attributes": {
                            "name": "JUP / SOL",
                            "address": "C8Gr6AUuq9hEdSYJzoEpNcdjpojPZwqG5MtQbeouNNwg",
                            "base_token_price_usd": "0.19",
                            "reserve_in_usd": "1000",
                            "price_change_percentage": {"h1": "1.5", "h24": "-6"},
                            "volume_usd": {"h24": "50"},
                            "pool_created_at": "2026-12-11T04:32:53Z",
                        },
                        "relationships": {
                            "base_token": {"data": {"id": "tok", "type": "token"}},
                            "dex": {"data": {"id": "raydium", "type": "dex"}},
                        },
                    }
                ],
                "included": [
                    {"id": "tok", "type": "token", "attributes": {"symbol": "jup", "address": jup}},
                    {"id": "raydium", "type": "dex", "attributes": {"name": "Raydium"}},
                ],
            },
            5,
        )
        self.assertEqual(pools[0].symbol, "JUP")
        self.assertEqual(pools[0].base_address, jup)
        self.assertEqual(pools[0].dex, "Raydium")
        self.assertEqual(pools[0].change_1h, 1.5)

    def test_geckoterminal_shape(self):
        payload = {
            "data": {
                "attributes": {
                    "token_prices": {JUP: "0.19", WRAPPED_SOL_MINT: "58.3"},
                }
            }
        }
        parsed = parse_token_price_map(payload)
        self.assertEqual(parsed[JUP], 0.19)
        self.assertAlmostEqual(parsed[WRAPPED_SOL_MINT], 58.3)

    def test_simple_token_price_shape(self):
        payload = {JUP: {"usd": 0.2, "usd_market_cap": 10, "usd_24h_vol": 3, "usd_24h_change": -1}}
        self.assertEqual(parse_token_price_map(payload)[JUP], 0.2)

    def test_swap_plan_url(self):
        demo = "https://api.coingecko.com/api/v3/onchain/simple/networks/solana/token_price/abc"
        pro = swap_plan_url(demo)
        self.assertEqual(
            pro,
            "https://pro-api.coingecko.com/api/v3/onchain/simple/networks/solana/token_price/abc",
        )
        self.assertEqual(swap_plan_url(pro), demo)
        self.assertIsNone(swap_plan_url("https://api.geckoterminal.com/api/v2/networks/solana/new_pools"))


class TokenScreenTests(unittest.IsolatedAsyncioTestCase):
    async def test_top_holders_429_does_not_blank_the_screen(self):
        from bot.models import TokenSnapshot
        from bot.service import MarketService

        class FakeCG:
            async def fetch_token(self, mint):
                return TokenSnapshot(
                    name="Jupiter",
                    symbol="JUP",
                    address=mint,
                    price=0.19,
                    fdv=1,
                    market_cap=1,
                    liquidity=1,
                    volume_24h=1,
                    pools=[],
                    coin_id="jupiter-exchange-solana",
                )

            async def fetch_token_pools(self, mint):
                raise ApiError(429, "busy")

            async def get(self, *args, **kwargs):
                raise ApiError(429, "busy")

            async def fetch_security(self, mint):
                raise ApiError(429, "busy")

            async def fetch_top_holders(self, mint):
                raise ApiError(429, "busy")

        settings = load_settings({})
        text = await MarketService(FakeCG(), None, settings).token_text(JUP)
        self.assertIn("Jupiter", text)
        self.assertIn("Holders: Not available", text)
        self.assertIn("Market data powered by CoinGecko API.", text)


class PlanFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_analyst_key_on_demo_plan_retries_pro(self):
        settings = load_settings({"COINGECKO_PLAN": "demo", "COINGECKO_API_KEY": "analyst-key"})
        client = CoinGeckoClient(settings)
        client._pace.interval = 0
        seen = []

        class Fake:
            async def get(self, url, params=None, headers=None):
                seen.append((url, dict(headers or {})))
                if url.startswith("https://pro-api.coingecko.com"):
                    return httpx.Response(200, json={"ok": True})
                return httpx.Response(401, json={"status": {"error_message": "use the pro host"}})

        client._client = Fake()
        payload = await client.get("ping")
        self.assertEqual(payload, {"ok": True})
        self.assertEqual(client._plan, "pro")
        self.assertEqual(seen[0][1].get("x-cg-demo-api-key"), "analyst-key")
        self.assertEqual(seen[1][1].get("x-cg-pro-api-key"), "analyst-key")
        self.assertNotIn("x-cg-demo-api-key", seen[1][1])


class AlertTests(unittest.TestCase):
    def test_target_price_fires_once(self):
        self.assertTrue(target_hit("above", 1.2, 1.0))
        self.assertFalse(target_hit("above", 0.9, 1.0))
        self.assertTrue(target_hit("below", 0.4, 0.5))
        watch = Watch(3, 9, JUP, 0, None, "JUP", "", "", None, "target", "above", 1.0, "active")
        fired = evaluate_watches([watch], {JUP: 1.2}, "Solana Token Scout")
        self.assertTrue(fired[0].consume)
        self.assertIn("will not fire again", fired[0].message)
        watch.status = "triggered"
        self.assertEqual(evaluate_watches([watch], {JUP: 2.0}, "Solana Token Scout"), [])

    def test_threshold(self):
        self.assertFalse(should_alert(100, 104, 5))
        self.assertTrue(should_alert(100, 105, 5))
        self.assertTrue(should_alert(100, 94, 5))
        self.assertFalse(should_alert(None, 10, 5))
        self.assertFalse(should_alert(0, 10, 5))

    def test_evaluate_sets_baseline_then_alerts(self):
        watch = Watch(1, 9, JUP, 5, None, "JUP", "", "", None)
        first = evaluate_watches([watch], {JUP: 1.0}, "Solana Token Scout")
        self.assertIsNone(first[0].message)
        self.assertEqual(first[0].price, 1.0)
        watch.anchor_price = 1.0
        second = evaluate_watches([watch], {JUP: 1.06}, "Solana Token Scout")
        self.assertIn("Market data powered by CoinGecko API.", second[0].message)
        self.assertIn("does not predict prices", second[0].message)
        self.assertNotIn("buy", second[0].message.lower())


class StorageTests(unittest.TestCase):
    def test_upsert_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            store = WatchStore(f"{folder}/watches.db")
            row = store.upsert(42, JUP, 5, "JUP", 0.2)
            self.assertEqual(row.chat_id, 42)
            again = store.upsert(42, JUP, 8, "JUP", 0.3)
            self.assertEqual(again.threshold_pct, 8)
            self.assertEqual(len(store.list_for_chat(42)), 1)
            store.mark_alert(again.id, 0.4)
            updated = store.get(42, JUP)
            self.assertEqual(updated.anchor_price, 0.4)
            self.assertIsNotNone(updated.last_alerted_at)
            self.assertTrue(store.delete(42, JUP))
            self.assertEqual(store.list_for_chat(42), [])
            store.close()


if __name__ == "__main__":
    unittest.main()
