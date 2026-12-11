"""Button menu: one full-width button per row, short callback data, per-chat pending input."""

from dataclasses import dataclass

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

BACK_LABEL = "🏠 Back to main menu"
BACK_DATA = "m:home"
PRESET_PERCENTS = (5, 10, 20, 50)

MAIN_BUTTONS = (
    ("🔥 Trending Pools", "m:trend"),
    ("🆕 New Pools", "m:new"),
    ("💰 Token Price", "m:price"),
    ("🧬 Token Info", "m:token"),
    ("👛 Wallet Scanner", "m:wallet"),
    ("🔔 Price Alerts", "m:alerts"),
    ("ℹ️ Help", "m:help"),
)

PROMPTS = {
    "price": (
        "💰 Token Price",
        "Send a symbol or a Solana mint.\nExample: <code>JUP</code>",
    ),
    "token": (
        "🧬 Token Info",
        "Send a Solana mint address.",
    ),
    "wallet": (
        "👛 Wallet Scanner",
        "Send a Solana wallet address.",
    ),
    "alert": (
        "🔔 Price Alerts",
        "Send a Solana mint to watch.",
    ),
}

EXPIRED_TEXT = "That button expired. Open the menu again."


@dataclass(frozen=True)
class MenuAction:
    kind: str
    key: str = ""
    percent: int = 0
    watch_id: int = 0
    direction: str = ""


def _rows(buttons: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    keyboard = []
    for label, data in buttons:
        if len(data.encode("utf-8")) > 64:
            raise ValueError(f"callback data is longer than 64 bytes: {data!r}")
        keyboard.append([InlineKeyboardButton(label, callback_data=data)])
    return InlineKeyboardMarkup(keyboard)


def main_menu_markup() -> InlineKeyboardMarkup:
    return _rows(list(MAIN_BUTTONS))


def back_markup() -> InlineKeyboardMarkup:
    return _rows([(BACK_LABEL, BACK_DATA)])


def busy_markup(refresh: str | None = None) -> InlineKeyboardMarkup:
    buttons: list[tuple[str, str]] = []
    if refresh and len(refresh.encode("utf-8")) <= 64:
        buttons.append(("🔄 Refresh", refresh))
    buttons.append((BACK_LABEL, BACK_DATA))
    return _rows(buttons)


def result_markup(screen: str, key: str = "", *, offer_alert: bool = False) -> InlineKeyboardMarkup:
    buttons: list[tuple[str, str]] = []
    if screen in {"trend", "new"}:
        buttons.append(("🔄 Refresh", f"r:{screen}"))
    else:
        buttons.append(("🔄 Refresh", f"r:{screen}:{key}"))
        if offer_alert and key:
            buttons.append(("🔔 Set alert", f"a:ask:{key}"))
    buttons.append((BACK_LABEL, BACK_DATA))
    return _rows(buttons)


def direction_markup(key: str) -> InlineKeyboardMarkup:
    return _rows(
        [
            ("Above", f"a:dir:above:{key}"),
            ("Below", f"a:dir:below:{key}"),
            (BACK_LABEL, BACK_DATA),
        ]
    )


def pool_list_markup(pools, *, mode: str, refresh: str) -> InlineKeyboardMarkup:
    from bot.addresses import is_solana_address

    buttons: list[tuple[str, str]] = []
    for index, pool in enumerate(pools, start=1):
        if mode == "detail" and pool.address and is_solana_address(pool.address):
            label = f"{index}. {pool.symbol or pool.name}"
            buttons.append((label[:40], f"d:{pool.address}"))
        if mode == "token" and pool.base_address and is_solana_address(pool.base_address):
            label = f"🧬 {pool.symbol or pool.name or 'token'}"
            buttons.append((label[:40], f"i:{pool.base_address}"))
    buttons.append(("🔄 Refresh", refresh))
    buttons.append((BACK_LABEL, BACK_DATA))
    return _rows(buttons)


def choice_markup(pairs: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    buttons = [(label[:40], data) for label, data in pairs]
    buttons.append((BACK_LABEL, BACK_DATA))
    return _rows(buttons)


def percent_markup(key: str) -> InlineKeyboardMarkup:
    buttons = [(f"{percent}%", f"a:pct:{percent}:{key}") for percent in PRESET_PERCENTS]
    buttons.append((BACK_LABEL, BACK_DATA))
    return _rows(buttons)


def alerts_markup(rows: list[tuple[str, int]]) -> InlineKeyboardMarkup:
    buttons = [(f"❌ {label}", f"a:del:{watch_id}") for label, watch_id in rows]
    buttons.append(("➕ New alert", "a:new"))
    buttons.append((BACK_LABEL, BACK_DATA))
    return _rows(buttons)


def alert_button_label(symbol: str | None, mint: str) -> str:
    raw = (symbol or "").strip()
    if not raw:
        raw = mint if len(mint) <= 12 else f"{mint[:4]}…{mint[-4:]}"
    cleaned = "".join(char for char in raw if char.isprintable())
    cleaned = cleaned[:20] or "alert"
    return f"❌ {cleaned}"


def prompt_text(kind: str) -> str:
    title, body = PROMPTS[kind]
    return f"<b>{title}</b>\n{body}"


def pack(kind: str, primary: str, extra: str = "") -> str:
    safe_primary = primary.replace("\t", " ").strip()
    safe_extra = extra.replace("\t", " ").strip()
    return f"{kind}\t{safe_primary}\t{safe_extra}"


def unpack(value: str) -> tuple[str, str, str]:
    parts = value.split("\t")
    kind = parts[0] if parts else ""
    primary = parts[1] if len(parts) > 1 else ""
    extra = parts[2] if len(parts) > 2 else ""
    return kind, primary, extra


def parse_callback(data: str | None) -> MenuAction | None:
    if not data or len(data.encode("utf-8")) > 64:
        return None
    parts = data.split(":")
    head = parts[0]
    if head == "m" and len(parts) == 2 and parts[1] in {
        "home",
        "trend",
        "new",
        "price",
        "token",
        "wallet",
        "alerts",
        "help",
    }:
        return MenuAction(parts[1])
    if head == "r" and len(parts) == 2 and parts[1] in {"trend", "new"}:
        return MenuAction(f"refresh_{parts[1]}")
    if head == "r" and len(parts) == 3 and parts[1] in {"price", "token", "wallet"} and _key(parts[2]):
        return MenuAction(f"refresh_{parts[1]}", key=parts[2])
    if data == "a:new":
        return MenuAction("alert_new")
    if head == "a" and len(parts) == 3 and parts[1] == "ask" and _key(parts[2]):
        return MenuAction("alert_ask", key=parts[2])
    if (
        head == "a"
        and len(parts) == 4
        and parts[1] == "pct"
        and parts[2].isdigit()
        and int(parts[2]) in PRESET_PERCENTS
        and _key(parts[3])
    ):
        return MenuAction("alert_set", key=parts[3], percent=int(parts[2]))
    if head == "a" and len(parts) == 3 and parts[1] == "del" and parts[2].isdigit() and int(parts[2]) > 0:
        return MenuAction("alert_del", watch_id=int(parts[2]))
    if (
        head == "a"
        and len(parts) == 4
        and parts[1] == "dir"
        and parts[2] in {"above", "below"}
        and _key(parts[3])
    ):
        return MenuAction("alert_dir", key=parts[3], direction=parts[2])
    if head == "d" and len(parts) == 2 and _address(parts[1]):
        return MenuAction("pool", key=parts[1])
    if head == "i" and len(parts) == 2 and _address(parts[1]):
        return MenuAction("inspect", key=parts[1])
    if head == "c" and len(parts) == 2 and _key(parts[1]):
        return MenuAction("coin", key=parts[1])
    return None


def _address(value: str) -> bool:
    from bot.addresses import is_solana_address

    return is_solana_address(value)


def _key(value: str) -> bool:
    return bool(value) and len(value) <= 16 and all(char in "0123456789abcdef" for char in value)


class MenuStore:
    """Pending text input and short callback keys. Keys are not full mint addresses."""

    def __init__(self) -> None:
        self._pending: dict[int, tuple[str, int | None]] = {}
        self._payload: dict[int, str] = {}
        self._taken: dict[int, str] = {}
        self._values: dict[tuple[int, str], str] = {}
        self._seq = 0

    def set_pending(self, chat_id: int, kind: str, message_id: int | None, payload: str = "") -> None:
        self._pending[chat_id] = (kind, message_id)
        self._payload[chat_id] = payload

    def take_pending(self, chat_id: int) -> tuple[str, int | None] | None:
        item = self._pending.pop(chat_id, None)
        self._taken[chat_id] = self._payload.pop(chat_id, "")
        return item

    def taken_payload(self, chat_id: int) -> str:
        return self._taken.pop(chat_id, "")

    def clear(self, chat_id: int) -> None:
        self._pending.pop(chat_id, None)

    def remember(self, chat_id: int, value: str) -> str:
        self._seq += 1
        key = format(self._seq, "x")
        self._values[(chat_id, key)] = value
        if len(self._values) > 400:
            self._values.pop(next(iter(self._values)))
        return key

    def lookup(self, chat_id: int, key: str) -> str | None:
        return self._values.get((chat_id, key))

    def save(self, chat_id: int, key: str, value: str) -> bool:
        token = (chat_id, key)
        if token not in self._values:
            return False
        self._values[token] = value
        return True
