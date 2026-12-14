import random
import unittest

from bot.formatters import clip_html, format_pool_list, open_html_tags
from bot.menu_handlers import _clip
from bot.models import PoolRow

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _addr(i: int) -> str:
    return (_B58[i % 58] * 5 + _B58[(i * 7) % 58] * 30)[:44]


def _pools(count: int) -> list[PoolRow]:
    return [
        PoolRow(
            name=f"VeryLongTokenName{i} / SOL",
            address=_addr(i),
            price=0.0001234 * i,
            change_24h=12.3 * i,
            liquidity=123456.7 * i,
            volume_24h=98765.4 * i,
            fdv=None,
            market_cap=None,
            dex="Raydium (CLMM)",
            created_at="2026-12-10T10:00:00Z",
            symbol=f"VLT{i}",
            change_1h=-3.2,
        )
        for i in range(1, count + 1)
    ]


class ClipHtmlTests(unittest.TestCase):
    def assert_valid_html(self, text: str) -> None:
        self.assertEqual(open_html_tags(text), [], f"unbalanced HTML: ...{text[-160:]!r}")

    def test_short_text_unchanged(self):
        text = '<b>hi</b> <a href="https://x.com/a">a</a>'
        self.assertEqual(clip_html(text), text)
        self.assertEqual(clip_html("x" * 4000), "x" * 4000)

    def test_realistic_trending_pools_message(self):
        text = format_pool_list("🔥 Trending Pools", _pools(20), show_created=False)
        self.assertGreater(len(text), 4200)
        # The old naive cut landed inside an <a ...> tag.
        old = text[:3900].rstrip() + "\n…"
        self.assertNotEqual(open_html_tags(old), [])
        clipped = clip_html(text)
        self.assertLessEqual(len(clipped), 4096)
        self.assert_valid_html(clipped)
        self.assertIn("…", clipped)
        self.assertIn("Market data powered by CoinGecko API.", clipped)
        self.assertIn("Not financial advice.", clipped)
        self.assertIn("<b>1.</b>", clipped)
        self.assertEqual(_clip(text), clipped)

    def test_cut_at_every_offset_across_the_links(self):
        # Force the hard-cut path with one giant line, cut at every position.
        line = " · ".join(
            f'<a href="https://www.geckoterminal.com/solana/pools/{_addr(i)}">Pool {i} &amp; more</a>'
            for i in range(1, 120)
        )
        text = "<b>Links</b> " + line
        self.assertGreater(len(text), 4200)
        for limit in range(3700, 3901, 7):
            clipped = clip_html(text, limit=limit)
            self.assertLessEqual(len(clipped), limit)
            self.assert_valid_html(clipped)

    def test_nested_tags_closed_in_reverse_order(self):
        text = "<blockquote><b>bold <i>italic <code>" + "x" * 5000 + "</code></i></b></blockquote>"
        clipped = clip_html(text)
        self.assert_valid_html(clipped)
        self.assertTrue(clipped.endswith("</code></i></b></blockquote>\n…"))

    def test_line_boundary_when_no_block_boundary(self):
        text = "\n".join(f'<b>{i}.</b> <a href="https://solscan.io/token/{_addr(i)}">T{i}</a>' for i in range(300))
        clipped = clip_html(text)
        self.assertLessEqual(len(clipped), 3900)
        self.assert_valid_html(clipped)
        self.assertTrue(clipped.endswith("</a>\n…"))

    def test_random_fuzz_never_breaks_tags(self):
        rng = random.Random(1234)

        def leaf():
            kind = rng.randrange(5)
            a = _addr(rng.randint(0, 57))
            if kind == 0:
                return f'<a href="https://solscan.io/account/{a}">Solscan &amp; co</a>'
            if kind == 1:
                return f"<code>{a}</code>"
            if kind == 2:
                return "<i>note &lt;x&gt; &amp; y</i>"
            if kind == 3:
                return f"<b>{rng.randint(1, 99)}.</b>"
            return "Price $0.0012 · 24h +3.4%"

        for _ in range(300):
            blocks = []
            while sum(len(b) for b in blocks) < rng.randint(3900, 7000):
                lines = []
                for _ in range(rng.randint(1, 5)):
                    line = " · ".join(leaf() for _ in range(rng.randint(1, 3)))
                    if rng.random() < 0.2:
                        line = f"<blockquote>{line}</blockquote>"
                    lines.append(line)
                blocks.append("\n".join(lines))
            text = "\n\n".join(blocks)
            if rng.random() < 0.5:
                text += "\n\nMarket data powered by CoinGecko API.\nNot financial advice."
            self.assert_valid_html(text)
            clipped = clip_html(text)
            self.assertLessEqual(len(clipped), 3900)
            self.assert_valid_html(clipped)


if __name__ == "__main__":
    unittest.main()
