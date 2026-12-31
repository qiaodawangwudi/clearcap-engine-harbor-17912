"""Legacy unbounded dictionary cache (BUG: memory leak, no LRU cap, no TTL expiry, no lock)."""
from __future__ import annotations

from typing import Any


class ClearingCache:
    def __init__(self, max_entries: int = 256, ttl_sec: float = 60.0) -> None:
        self.max_entries = max_entries
        self.ttl_sec = ttl_sec
        self._store: dict[str, Any] = {}

    def get(self, key: str) -> Any:
        return self._store.get(key)

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    def invalidate_merchant(self, merchant_id: str) -> None:
        _ = merchant_id

    def invalidate_all(self) -> None:
        pass

    def size(self) -> int:
        return len(self._store)


CLEARING_CACHE = ClearingCache(max_entries=256, ttl_sec=60.0)
