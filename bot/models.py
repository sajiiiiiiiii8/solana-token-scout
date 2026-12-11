from dataclasses import dataclass, field


@dataclass
class PriceQuote:
    name: str
    symbol: str
    price: float | None
    change_24h: float | None
    market_cap: float | None
    volume: float | None
    mint: str | None
    coin_id: str | None
    note: str | None = None
    last_updated: str | None = None


@dataclass
class PoolRow:
    name: str
    address: str
    price: float | None
    change_24h: float | None
    liquidity: float | None
    volume_24h: float | None
    fdv: float | None
    market_cap: float | None
    dex: str | None
    created_at: str | None
    symbol: str | None = None
    change_1h: float | None = None
    base_address: str | None = None


@dataclass
class SecurityInfo:
    gt_score: float | None
    gt_verified: bool
    mint_authority: str
    freeze_authority: str
    honeypot: str | None
    holder_count: int | None
    distribution: list[tuple[str, float | None]] = field(default_factory=list)


@dataclass
class HolderRow:
    rank: int | None
    address: str
    label: str | None
    amount: float | None
    percentage: float | None
    value_usd: float | None


@dataclass
class TokenSnapshot:
    name: str
    symbol: str
    address: str
    price: float | None
    fdv: float | None
    market_cap: float | None
    liquidity: float | None
    volume_24h: float | None
    pools: list[PoolRow]
    coin_id: str | None
    change_24h: float | None = None
    total_supply: float | None = None
    circulating_supply: float | None = None
    change_7d: float | None = None


@dataclass
class Watch:
    id: int
    chat_id: int
    mint: str
    threshold_pct: float
    anchor_price: float | None
    symbol: str | None
    created_at: str
    updated_at: str
    last_alerted_at: str | None
    mode: str = "percent"
    direction: str | None = None
    target_price: float | None = None
    status: str = "active"


@dataclass
class AlertDecision:
    watch_id: int
    chat_id: int
    price: float
    message: str | None
    consume: bool = False


@dataclass
class PriceChoice:
    coin_id: str
    name: str
    symbol: str
    rank: int | None = None
