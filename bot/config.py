"""Environment-only settings. A local .env file is read if present and does not override the process environment."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bot.branding import DEFAULT_DISPLAY_NAME

DEMO_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"


def _load_dotenv() -> None:
    path = Path.cwd() / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _blank(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


def _poll_seconds(source: Mapping[str, str]) -> int:
    raw = (source.get("WATCH_POLL_SECONDS") or "90").strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("WATCH_POLL_SECONDS must be an integer number of seconds") from exc
    return max(30, min(value, 3600))


@dataclass(frozen=True)
class Settings:
    telegram_token: str | None
    coingecko_api_key: str | None
    coingecko_plan: str
    solana_rpc_url: str
    bot_display_name: str
    watch_db_path: str
    watch_poll_seconds: int
    max_alerts: int

    @property
    def cg_base(self) -> str:
        if self.coingecko_plan == "pro":
            return PRO_BASE
        return DEMO_BASE

    @property
    def cg_key_header(self) -> dict[str, str]:
        if not self.coingecko_api_key:
            return {}
        if self.coingecko_plan == "pro":
            return {"x-cg-pro-api-key": self.coingecko_api_key}
        return {"x-cg-demo-api-key": self.coingecko_api_key}

    @property
    def request_interval(self) -> float:
        # Keyless CoinGecko and GeckoTerminal pools are about 5 calls a minute.
        return 0.25 if self.coingecko_api_key else 1.2


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    if environ is None:
        _load_dotenv()
        source: Mapping[str, str] = os.environ
    else:
        source = environ
    plan = (source.get("COINGECKO_PLAN") or "demo").strip().lower()
    if plan not in {"demo", "pro"}:
        raise ValueError("COINGECKO_PLAN must be demo or pro")
    name = _blank(source.get("BOT_DISPLAY_NAME")) or DEFAULT_DISPLAY_NAME
    rpc = _blank(source.get("SOLANA_RPC_URL")) or DEFAULT_RPC
    data_dir = _blank(source.get("DATA_DIR")) or "data"
    db_path = _blank(source.get("WATCH_DB_PATH")) or str(Path(data_dir) / "watches.db")
    raw_cap = (source.get("MAX_ALERTS") or "10").strip()
    try:
        max_alerts = int(raw_cap)
    except ValueError as exc:
        raise ValueError("MAX_ALERTS must be an integer") from exc
    max_alerts = max(1, min(max_alerts, 50))
    return Settings(
        telegram_token=_blank(source.get("TELEGRAM_BOT_TOKEN")),
        coingecko_api_key=_blank(source.get("COINGECKO_API_KEY")),
        coingecko_plan=plan,
        solana_rpc_url=rpc,
        bot_display_name=name,
        watch_db_path=db_path,
        watch_poll_seconds=_poll_seconds(source),
        max_alerts=max_alerts,
    )
