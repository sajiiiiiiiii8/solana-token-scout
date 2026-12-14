"""Telegram HTML messages. The same strings are what demo mode renders as text."""

import re
from datetime import datetime, timezone
from decimal import Decimal

from bot.branding import DATA_ATTRIBUTION, DISCLAIMER, POWERED_BY, credit_html
from bot.models import HolderRow, PoolRow, PriceQuote, SecurityInfo, TokenSnapshot

_COIN_ID = re.compile(r"^[A-Za-z0-9-]+$")
_ANCHOR = re.compile(r'<a href="([^"]+)">([^<]*)</a>')
_TAG = re.compile(r"<[^>]+>")


def esc(value: object) -> str:
    text = "" if value is None else str(value)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def href(url: str, label: str) -> str:
    safe = url.replace('"', "%22")
    return f'<a href="{safe}">{esc(label)}</a>'


def num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            return None
        return number
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text or text.lower() in {"null", "none", "nan"}:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def format_price(value) -> str:
    parsed = num(value)
    if parsed is None:
        return "Not available"
    sign = "-" if parsed < 0 else ""
    magnitude = abs(parsed)
    if magnitude == 0:
        return "$0"
    if magnitude >= 1000:
        body = f"{magnitude:,.2f}"
    elif magnitude >= 1:
        body = f"{magnitude:,.4f}"
    elif magnitude >= 0.01:
        body = f"{magnitude:.4f}"
    elif magnitude >= 0.0001:
        body = f"{magnitude:.6f}"
    elif magnitude >= 0.00000001:
        body = f"{magnitude:.10f}".rstrip("0").rstrip(".")
    else:
        body = f"{magnitude:.4e}"
    return f"{sign}${body}"


def format_usd(value) -> str:
    parsed = num(value)
    if parsed is None:
        return "Not available"
    sign = "-" if parsed < 0 else ""
    magnitude = abs(parsed)
    if magnitude >= 1_000_000_000_000:
        body = f"{magnitude / 1_000_000_000_000:.2f}T"
    elif magnitude >= 1_000_000_000:
        body = f"{magnitude / 1_000_000_000:.2f}B"
    elif magnitude >= 1_000_000:
        body = f"{magnitude / 1_000_000:.2f}M"
    elif magnitude >= 10_000:
        body = f"{magnitude / 1_000:.2f}K"
    elif magnitude >= 1:
        body = f"{magnitude:,.2f}"
    elif magnitude >= 0.01:
        body = f"{magnitude:.2f}"
    else:
        body = f"{magnitude:.4f}".rstrip("0").rstrip(".") or "0"
    return f"{sign}${body}"


def format_pct(value) -> str:
    parsed = num(value)
    if parsed is None:
        return "Not available"
    return f"{parsed:+.2f}%"


def format_amount(value) -> str:
    if value is None:
        return "Not available"
    number = float(value)
    magnitude = abs(number)
    if magnitude >= 1_000_000_000:
        return f"{number / 1_000_000_000:.2f}B"
    if magnitude >= 1_000_000:
        return f"{number / 1_000_000:.2f}M"
    if magnitude >= 1000:
        return f"{number:,.2f}"
    if magnitude >= 1:
        text = f"{number:,.4f}".rstrip("0").rstrip(".")
        return text
    text = f"{number:.6f}".rstrip("0").rstrip(".")
    return text or "0"


def _unix_time(value) -> str | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError):
        return None


def format_time(value: str | None) -> str:
    if not value:
        return "Not available"
    text = value.strip().replace("T", " ")
    if "." in text:
        text = text.split(".", 1)[0]
    if text.endswith("Z"):
        text = text[:-1]
    return text.strip() + " UTC"


def short_addr(value: str) -> str:
    if len(value) <= 12:
        return value
    return f"{value[:4]}…{value[-4:]}"


def market_footer(extra: str | None = None) -> str:
    lines = []
    if extra:
        lines.append(esc(extra))
    lines.append(POWERED_BY)
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def command_list() -> str:
    rows = [
        "/price <code>&lt;symbol or mint&gt;</code> — price, 24h change, market cap, volume",
        "/token <code>&lt;mint&gt;</code> — onchain price, FDV, liquidity, pools, holders",
        "/trending — trending Solana pools",
        "/newpools — newest Solana pools",
        "/watch <code>&lt;mint&gt; &lt;percent&gt;</code> — alert when the price moves",
        "/watches — list alerts in this chat",
        "/unwatch <code>&lt;mint&gt;</code> — remove an alert",
        "/wallet <code>&lt;address&gt;</code> — SOL and token balances in USD",
        "/menu — open the button menu",
        "/help — commands and disclaimer",
    ]
    return "\n".join(rows)


def start_message(display_name: str) -> str:
    lines = [
        f"<b>🔎 {esc(display_name)}</b>",
        "Choose an option:",
        "",
        f"<i>{esc(DISCLAIMER)}</i>",
        f"<i>{esc(DATA_ATTRIBUTION)}</i>",
        "",
        credit_html(),
    ]
    return "\n".join(lines)


def help_message(display_name: str) -> str:
    lines = [
        f"<b>ℹ️ {esc(display_name)}</b>",
        "Solana Token Scout looks up CoinGecko market data and public Solana balances. "
        "It does not trade, sign transactions, or ask for a private key or seed phrase.",
        "",
        "<b>Menu</b>",
        "Open /start or /menu. Each button is one row. Back to main menu returns here.",
        "Trending Pools and New Pools load Solana DEX pools. New pools are labeled NEW / unvetted. "
        "Use the row buttons to open a pool or a token.",
        "Token Price accepts a name, symbol, or mint. If several Solana assets match, pick one.",
        "Token Info needs a mint and shows price, supply, liquidity, pools, and links. "
        "Holders appear only when CoinGecko returns them; otherwise the line says Not available.",
        "Wallet Scanner reads SOL plus SPL Token and Token-2022 accounts from SOLANA_RPC_URL, "
        "values them with onchain token prices, and lists about five recent signatures.",
        "Price Alerts: send a mint, then a target USD price, then Above or Below. "
        "The background job checks about every 90 seconds, batches prices, and fires each target alert once.",
        "",
        command_list(),
        "",
        "<b>Data limits</b>",
        "CoinGecko responses are cached for a short time. Onchain pool data is as fresh as CoinGecko or "
        "the public GeckoTerminal fallback. The public Solana RPC rate-limits busy callers. "
        "A missing figure is shown as Not available and is never invented.",
        f"{POWERED_BY}",
        "",
        f"<i>{esc(DISCLAIMER)}</i>",
        f"<i>{esc(DATA_ATTRIBUTION)}</i>",
        "",
        credit_html(),
    ]
    return "\n".join(lines)


def format_price_quote(quote: PriceQuote) -> str:
    label = f"{quote.name} ({quote.symbol})"
    if quote.coin_id and _COIN_ID.match(quote.coin_id):
        title = href(f"https://www.coingecko.com/en/coins/{quote.coin_id}", label)
    else:
        title = esc(label)
    lines = [
        f"<b>{title}</b>",
        f"Price: <b>{format_price(quote.price)}</b>",
        f"24h: {format_pct(quote.change_24h)}",
        f"Market cap: {format_usd(quote.market_cap)}",
        f"Volume 24h: {format_usd(quote.volume)}",
        f"Updated: {format_time(quote.last_updated)}",
    ]
    if quote.mint:
        lines.append(f"Mint: <code>{esc(quote.mint)}</code>")
        lines.append(_address_links(quote.mint, quote.coin_id))
    if quote.note:
        lines.append(esc(quote.note))
    lines.extend(["", market_footer()])
    return "\n".join(lines)


def _pool_title(pool: PoolRow) -> str:
    if pool.address:
        return href(f"https://www.geckoterminal.com/solana/pools/{pool.address}", pool.name)
    return esc(pool.name)


def format_age(value: str | None) -> str:
    if not value:
        return "Not available"
    raw = value.strip().replace("Z", "+00:00")
    try:
        created = datetime.fromisoformat(raw)
    except ValueError:
        return format_time(value)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    seconds = max(0, int((datetime.now(timezone.utc) - created).total_seconds()))
    if seconds < 3600:
        age = f"{max(1, seconds // 60)}m ago"
    elif seconds < 86400:
        age = f"{seconds // 3600}h ago"
    else:
        age = f"{seconds // 86400}d ago"
    return f"{age} · {format_time(value)}"


def _address_links(address: str, coin_id: str | None = None) -> str:
    parts = [
        href(f"https://www.geckoterminal.com/solana/tokens/{address}", "GeckoTerminal"),
        href(f"https://solscan.io/token/{address}", "Solscan"),
        href(f"https://explorer.solana.com/address/{address}", "Solana Explorer"),
    ]
    if coin_id and _COIN_ID.match(coin_id):
        parts.insert(0, href(f"https://www.coingecko.com/en/coins/{coin_id}", "CoinGecko"))
    return " · ".join(parts)


def _pool_links(address: str) -> str:
    return " · ".join(
        [
            href(f"https://www.geckoterminal.com/solana/pools/{address}", "GeckoTerminal"),
            href(f"https://solscan.io/account/{address}", "Solscan"),
        ]
    )


def format_pool_line(index: int, pool: PoolRow, *, show_created: bool, unvetted: bool = False) -> str:
    symbol = f" ({esc(pool.symbol)})" if pool.symbol else ""
    flag = "NEW / unvetted · " if unvetted else ""
    lines = [
        f"<b>{index}.</b> {flag}{_pool_title(pool)}{symbol}",
        (
            f"Price {format_price(pool.price)} · 1h {format_pct(pool.change_1h)} · "
            f"24h {format_pct(pool.change_24h)}"
        ),
        f"Liq {format_usd(pool.liquidity)} · Vol 24h {format_usd(pool.volume_24h)} · DEX {esc(pool.dex or 'Not available')}",
    ]
    if show_created:
        lines.append(f"Created: {format_age(pool.created_at)}")
    if pool.address:
        lines.append(f"Pool: <code>{esc(pool.address)}</code>")
        lines.append(_pool_links(pool.address))
    return "\n".join(lines)


def format_pool_list(title: str, pools: list[PoolRow], *, show_created: bool, unvetted: bool = False, note: str | None = None) -> str:
    lines = [f"<b>{esc(title)}</b>", ""]
    if unvetted:
        lines.append("These pools are NEW / unvetted. They are not the trending list.")
        lines.append("")
    if not pools:
        lines.append("No pools returned.")
    else:
        for index, pool in enumerate(pools, start=1):
            lines.append(format_pool_line(index, pool, show_created=show_created, unvetted=unvetted))
            lines.append("")
    lines.append(market_footer(note))
    return "\n".join(lines).strip()


def format_pool_detail(pool: PoolRow, note: str | None = None) -> str:
    body = format_pool_line(1, pool, show_created=True, unvetted=False)
    return "\n".join(["<b>Pool detail</b>", "", body, "", market_footer(note)])


def format_token(
    snapshot: TokenSnapshot,
    security: SecurityInfo | None,
    holders: list[HolderRow],
) -> str:
    label = f"{snapshot.name} ({snapshot.symbol})"
    if snapshot.address:
        title = href(
            f"https://www.geckoterminal.com/solana/tokens/{snapshot.address}",
            label,
        )
    else:
        title = esc(label)
    lines = [
        f"<b>{title}</b>",
        f"Mint: <code>{esc(snapshot.address)}</code>",
        f"Price: <b>{format_price(snapshot.price)}</b> · 24h {format_pct(snapshot.change_24h)}",
        f"FDV {format_usd(snapshot.fdv)} · MCap {format_usd(snapshot.market_cap)}",
        f"Liquidity {format_usd(snapshot.liquidity)} · Vol 24h {format_usd(snapshot.volume_24h)}",
        f"Total supply: {_supply(snapshot.total_supply)} · Circulating: {_supply(snapshot.circulating_supply)}",
        f"7d: {format_pct(snapshot.change_7d)}",
        "Liquidity is this token's reserve across its pools.",
        "",
    ]
    if snapshot.address:
        lines.append(_address_links(snapshot.address, snapshot.coin_id))
        lines.append("")
    if snapshot.pools:
        lines.append("<b>Top pools</b>")
        for index, pool in enumerate(snapshot.pools, start=1):
            name = _pool_title(pool)
            lines.append(
                f"{index}. {name} · Liq {format_usd(pool.liquidity)} · "
                f"Vol {format_usd(pool.volume_24h)}"
            )
        lines.append("")
    if security is not None:
        lines.append("<b>Security and holders</b>")
        if security.gt_score is not None:
            verified = " · GT verified" if security.gt_verified else ""
            lines.append(f"GT score: {security.gt_score:.1f}{verified}")
        lines.append(f"Mint authority: {esc(security.mint_authority)}")
        lines.append(f"Freeze authority: {esc(security.freeze_authority)}")
        if security.honeypot:
            lines.append(f"Honeypot: {esc(security.honeypot)}")
        if security.holder_count is not None:
            lines.append(f"Holders: {security.holder_count:,}")
        parts = [
            f"{label_} {pct:.2f}%"
            for label_, pct in security.distribution
            if pct is not None
        ]
        if parts:
            lines.append("Distribution: " + " · ".join(parts))
        lines.append("")
    if holders:
        lines.append("<b>Top holders</b>")
        for index, holder in enumerate(holders[:5], start=1):
            who = holder.label or short_addr(holder.address)
            bits = [esc(who)]
            if holder.percentage is not None:
                bits.append(f"{holder.percentage:.2f}%")
            if holder.value_usd is not None:
                bits.append(format_usd(holder.value_usd))
            rank = holder.rank or index
            lines.append(f"{rank}. " + " · ".join(bits))
        lines.append("")
    holder_count = security.holder_count if security is not None else None
    if holder_count is None:
        lines.append("Holders: Not available")
        lines.append("")
    elif security is None and not holders:
        lines.append("Holder and security details were not available on this CoinGecko plan.")
        lines.append("")
    lines.append(market_footer())
    return "\n".join(lines).strip()


def format_alert(
    display_name: str,
    symbol: str | None,
    mint: str,
    anchor: float,
    price: float,
    move: float,
    threshold: float,
) -> str:
    label = symbol or "Token"
    direction = "up" if move >= 0 else "down"
    lines = [
        f"<b>{esc(display_name)}</b>",
        (
            f"<b>{esc(label)}</b> moved {direction} <b>{format_pct(move)}</b> "
            f"(threshold {threshold:g}%)."
        ),
        f"{format_price(anchor)} → {format_price(price)}",
        f"Mint: <code>{esc(mint)}</code>",
        "",
        market_footer(),
    ]
    return "\n".join(lines)


def format_watch_saved(
    display_name: str,
    symbol: str | None,
    mint: str,
    threshold: float,
    anchor: float | None,
) -> str:
    label = symbol or "this mint"
    lines = [
        f"<b>{esc(display_name)}</b>",
        f"Watching <b>{esc(label)}</b> for a {threshold:g}% move.",
        f"Mint: <code>{esc(mint)}</code>",
    ]
    if anchor is not None:
        lines.append(f"Baseline: {format_price(anchor)}")
    else:
        lines.append("Baseline: the first successful price check will set it.")
    lines.extend(
        [
            "This chat is notified when the price moves at least that far from the baseline.",
            "",
            market_footer(),
        ]
    )
    return "\n".join(lines)


def format_watch_list(rows: list, display_name: str) -> str:
    lines = [f"<b>{esc(display_name)}</b>", "<b>🔔 Price Alerts</b>", ""]
    active = [row for row in rows if getattr(row, "status", "active") == "active"]
    if not active:
        lines.append("No active alerts.")
        lines.append("Send a mint, then a target USD price, then choose Above or Below.")
    else:
        for row in active:
            label = row.symbol or short_addr(row.mint)
            if getattr(row, "mode", "percent") == "target":
                lines.append(
                    f"• <b>{esc(label)}</b> · {esc(getattr(row, 'direction', '') or '')} "
                    f"{format_price(getattr(row, 'target_price', None))}"
                )
            else:
                baseline = format_price(row.anchor_price) if row.anchor_price else "waiting for a price"
                lines.append(f"• <b>{esc(label)}</b> · {row.threshold_pct:g}% · baseline {baseline}")
            lines.append(f"  <code>{esc(row.mint)}</code>")
    lines.extend(["", market_footer()])
    return "\n".join(lines)


def format_target_alert(symbol: str | None, mint: str, direction: str, target: float, price: float) -> str:
    label = symbol or "Token"
    lines = [
        "<b>🔔 Price alert</b>",
        f"<b>{esc(label)}</b> is {esc(direction)} {format_price(target)}.",
        f"Price now: {format_price(price)}",
        f"Mint: <code>{esc(mint)}</code>",
        "This alert has fired once and will not fire again.",
        "",
        market_footer(),
    ]
    return "\n".join(lines)


def format_choices(query: str, choices: list) -> str:
    lines = [
        "<b>💰 Token Price</b>",
        f"Several Solana assets match <code>{esc(query)}</code>. Choose one:",
        "",
    ]
    for index, choice in enumerate(choices, start=1):
        rank = f"rank {choice.rank}" if getattr(choice, "rank", None) else "rank Not available"
        lines.append(f"{index}. {esc(choice.name)} ({esc(choice.symbol)}) · {rank}")
    lines.extend(["", market_footer()])
    return "\n".join(lines)


def _supply(value) -> str:
    if value is None:
        return "Not available"
    return format_amount(value)


def format_wallet(
    address: str,
    sol: Decimal,
    sol_price: float | None,
    rows: list[dict],
    hidden: int,
    notes: list[str],
    signatures: list[dict] | None = None,
) -> str:
    lines = [
        f"<b>👛 Wallet Scanner</b> {href(f'https://solscan.io/account/{address}', short_addr(address))}",
        f"<code>{esc(address)}</code>",
        "This screen never asks for a private key or seed phrase. It only reads public balances.",
        "",
    ]
    sol_usd = float(sol) * sol_price if sol_price is not None else None
    if sol_usd is None:
        lines.append(f"SOL: <b>{format_amount(sol)}</b> (Not available)")
    else:
        lines.append(f"SOL: <b>{format_amount(sol)}</b> ({format_usd(sol_usd)})")
    lines.extend(["", "<b>Tokens</b>"])
    if not rows:
        lines.append("No SPL token balances found.")
    total = sol_usd or 0.0
    any_priced = sol_usd is not None
    for index, row in enumerate(rows, start=1):
        label = row.get("symbol") or short_addr(row["mint"])
        amount = format_amount(row["amount"])
        usd = row.get("usd")
        if usd is None:
            lines.append(f"{index}. <b>{esc(label)}</b> — {amount} (Not available)")
        else:
            any_priced = True
            total += usd
            lines.append(f"{index}. <b>{esc(label)}</b> — {amount} ({format_usd(usd)})")
        lines.append(f"   <code>{esc(row['mint'])}</code>")
    if hidden:
        lines.append(f"{hidden} more token balances were not priced in this reply.")
    for note in notes:
        lines.append(esc(note))
    if any_priced:
        lines.extend(["", f"Total portfolio value (priced): <b>{format_usd(total)}</b>"])
    lines.extend(["", "<b>Recent activity</b>"])
    if not signatures:
        lines.append("Not available")
    else:
        for item in signatures[:5]:
            sig = str(item.get("signature") or "")
            when = format_time(_unix_time(item.get("block_time")))
            status = "failed" if item.get("err") else "ok"
            if sig:
                lines.append(f"• {href(f'https://solscan.io/tx/{sig}', short_addr(sig))} · {when} · {status}")
            else:
                lines.append("• Not available")
    lines.extend(
        [
            "",
            market_footer(
                "Balances are read from a public Solana RPC. "
                "USD values use CoinGecko onchain token prices. "
                "SOL is valued at the wrapped SOL mint."
            ),
        ]
    )
    return "\n".join(lines).strip()


def html_to_text(html: str) -> str:
    text = html.replace("<br/>", "\n").replace("<br>", "\n")

    def _link(match: re.Match) -> str:
        url, label = match.group(1), match.group(2)
        return f"{label} ({url})"

    text = _ANCHOR.sub(_link, text)
    text = _TAG.sub("", text)
    text = (
        text.replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
    )
    lines = [line.rstrip() for line in text.splitlines()]
    return "\n".join(lines).strip() + "\n"


# --- Telegram length clipping that never breaks HTML tags ---------------------

TELEGRAM_SAFE_LIMIT = 3900
_CLIP_TRIGGER = 4000  # Telegram allows 4096; only clip messages longer than this.
_ELLIPSIS = "\n…"
_TG_TAGS = frozenset(
    {"a", "b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "span",
     "tg-spoiler", "tg-emoji", "code", "pre", "blockquote"}
)
_TAG_TOKEN = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(?:\s[^<>]*)?/?>")
_INCOMPLETE_ENTITY = re.compile(r"&[#A-Za-z0-9]*$")
_FOOTER_MARKERS = ("Market data powered by CoinGecko", DATA_ATTRIBUTION, "Not financial advice")


def open_html_tags(fragment: str) -> list[str] | None:
    """Stack of still-open Telegram HTML tags, or None if the fragment is malformed
    (stray/incomplete tag, mismatched or badly nested closing tag, cut entity)."""
    stack: list[str] = []
    pos = 0
    length = len(fragment)
    while pos < length:
        ch = fragment[pos]
        if ch == "<":
            match = _TAG_TOKEN.match(fragment, pos)
            if match is None:
                return None
            closing, name = match.group(1), match.group(2).lower()
            if name in _TG_TAGS:
                if closing:
                    if not stack or stack[-1] != name:
                        return None
                    stack.pop()
                else:
                    stack.append(name)
            pos = match.end()
            continue
        if ch == ">":
            return None  # a bare '>' must be escaped as &gt;
        if ch == "&":
            end = fragment.find(";", pos + 1, pos + 12)
            if end == -1 and _INCOMPLETE_ENTITY.fullmatch(fragment[pos:]):
                return None
        pos += 1
    return stack


def _repair_cut(fragment: str) -> str:
    """Make an arbitrary cut of valid HTML valid again: drop a partial tag or entity at
    the end and close whatever tags are still open, innermost first."""
    last_open = fragment.rfind("<")
    if last_open > fragment.rfind(">"):
        fragment = fragment[:last_open]
    fragment = _INCOMPLETE_ENTITY.sub("", fragment)
    stack = open_html_tags(fragment)
    if stack is None:
        # Malformed input: fall back to plain escaped text rather than risk a parse error.
        return esc(_TAG.sub("", fragment))
    return fragment + "".join(f"</{name}>" for name in reversed(stack))


def _split_footer(text: str) -> tuple[str, str]:
    idx = text.rfind("\n\n")
    if idx > 0:
        tail = text[idx + 2:]
        if len(tail) <= 800 and any(marker in tail for marker in _FOOTER_MARKERS):
            return text[:idx], tail
    return text, ""


def clip_html(text: str, limit: int = TELEGRAM_SAFE_LIMIT, trigger: int = _CLIP_TRIGGER) -> str:
    """Shorten a Telegram HTML message to about ``limit`` characters without ever
    leaving an unclosed or half-cut tag. Messages up to ``trigger`` chars are unchanged.

    Prefers dropping whole trailing blocks (separated by a blank line) or lines, then
    re-attaches the trailing "Market data powered by CoinGecko" / disclaimer footer when
    it fits. If a single line is too long, cuts inside it and repairs the markup."""
    if len(text) <= trigger:
        return text

    body, footer = _split_footer(text)
    attempts = []
    if footer:
        attempts.append((body, _ELLIPSIS + "\n\n" + footer))
    attempts.append((text, _ELLIPSIS))

    for source, suffix in attempts:
        budget = limit - len(suffix)
        if budget <= 0:
            continue
        if len(source) <= budget and open_html_tags(source.rstrip()) == []:
            return source.rstrip() + suffix
        window = source[: budget + 1]
        for sep in ("\n\n", "\n"):
            cut = window.rfind(sep)
            while cut > 0:
                prefix = source[:cut].rstrip()
                if prefix and open_html_tags(prefix) == []:
                    return prefix + suffix
                cut = window.rfind(sep, 0, cut)
        # No clean boundary: hard cut and repair.
        for cut in range(min(budget, len(source)), 0, -1):
            repaired = _repair_cut(source[:cut]).rstrip()
            if repaired and len(repaired) <= budget:
                return repaired + suffix
    return "…"
