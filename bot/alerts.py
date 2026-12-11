"""Decide which stored watches should notify, without talking to the network."""

from bot.formatters import format_alert, format_target_alert
from bot.models import AlertDecision, Watch


def price_move_percent(anchor: float, price: float) -> float | None:
    if anchor <= 0:
        return None
    return (price - anchor) / anchor * 100.0


def should_alert(anchor: float | None, price: float, threshold: float) -> bool:
    if anchor is None or anchor <= 0 or price <= 0:
        return False
    move = price_move_percent(anchor, price)
    if move is None:
        return False
    return abs(move) + 1e-9 >= threshold


def target_hit(direction: str, price: float, target: float) -> bool:
    if price <= 0 or target <= 0:
        return False
    if direction == "above":
        return price >= target
    if direction == "below":
        return price <= target
    return False


def evaluate_watches(
    watches: list[Watch],
    prices: dict[str, float],
    display_name: str,
) -> list[AlertDecision]:
    decisions: list[AlertDecision] = []
    for watch in watches:
        price = prices.get(watch.mint)
        if price is None or price <= 0:
            continue
        if getattr(watch, "status", "active") != "active":
            continue
        if getattr(watch, "mode", "percent") == "target":
            target = watch.target_price
            direction = watch.direction or ""
            if target is None or not target_hit(direction, price, target):
                continue
            message = format_target_alert(watch.symbol, watch.mint, direction, target, price)
            decisions.append(AlertDecision(watch.id, watch.chat_id, price, message, consume=True))
            continue
        if watch.anchor_price is None or watch.anchor_price <= 0:
            decisions.append(AlertDecision(watch.id, watch.chat_id, price, None))
            continue
        move = price_move_percent(watch.anchor_price, price)
        if move is None or abs(move) + 1e-9 < watch.threshold_pct:
            continue
        message = format_alert(
            display_name,
            watch.symbol,
            watch.mint,
            watch.anchor_price,
            price,
            move,
            watch.threshold_pct,
        )
        decisions.append(AlertDecision(watch.id, watch.chat_id, price, message))
    return decisions
