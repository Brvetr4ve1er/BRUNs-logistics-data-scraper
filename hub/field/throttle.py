"""Counts failures in memory. The hub runs a single web process, so that is enough."""
from django.core.cache import cache


class Throttle:
    def __init__(self, name: str, limit: int, window: int):
        self.name, self.limit, self.window = name, limit, window

    def _key(self, who: str) -> str:
        from hashlib import sha256
        return f"throttle:{self.name}:{sha256(who.encode()).hexdigest()}"

    def allowed(self, who: str) -> bool:
        return cache.get(self._key(who), 0) < self.limit

    def hit(self, who: str) -> None:
        if not cache.add(self._key(who), 1, self.window):
            try:
                cache.incr(self._key(who))
            except ValueError:  # expired in between
                cache.add(self._key(who), 1, self.window)

    def clear(self, who: str) -> None:
        cache.delete(self._key(who))
