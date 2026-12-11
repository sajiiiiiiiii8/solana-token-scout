import time


class TTLCache:
    def __init__(self, max_items: int = 256):
        self.max_items = max_items
        self._items: dict[str, tuple[float, object]] = {}

    def get(self, key: str):
        item = self._items.get(key)
        if item is None:
            return None
        fresh_until, stale_until, value = item
        now = time.monotonic()
        if now <= fresh_until:
            return value
        if now > stale_until:
            self._items.pop(key, None)
        return None

    def get_stale(self, key: str):
        item = self._items.get(key)
        if item is None:
            return None
        _fresh_until, stale_until, value = item
        if time.monotonic() > stale_until:
            self._items.pop(key, None)
            return None
        return value

    def set(self, key: str, value, ttl: float, stale_ttl: float | None = None) -> None:
        if len(self._items) >= self.max_items:
            self._items.pop(next(iter(self._items)), None)
        now = time.monotonic()
        keep = ttl if stale_ttl is None else max(ttl, stale_ttl)
        self._items[key] = (now + ttl, now + keep, value)
