"""Thread-safe bounded LRU + TTL ClearingCache (#17912)."""
from __future__ import annotations

from collections import OrderedDict
import threading
import time
from typing import Any


class ClearingCache:
    """Bounded OrderedDict LRU + TTL cache capping memory at <= max_entries."""

    def __init__(self, max_entries: int = 256, ttl_sec: float = 60.0) -> None:
        self.max_entries = max(1, int(max_entries))
        self.ttl_sec = float(ttl_sec)
        self._lock = threading.Lock()
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Any:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            exp, val = entry
            if time.monotonic() > exp:
                del self._store[key]
                return None
            self._store.move_to_end(key)
            return val

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            exp = time.monotonic() + self.ttl_sec
            self._store[key] = (exp, value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def invalidate_merchant(self, merchant_id: str) -> None:
        with self._lock:
            to_del = [k for k in self._store if merchant_id in k or k.endswith(":None")]
            for k in to_del:
                del self._store[k]

    def invalidate_all(self) -> None:
        with self._lock:
            self._store.clear()

    def size(self) -> int:
        with self._lock:
            return len(self._store)


CLEARING_CACHE = ClearingCache(max_entries=256, ttl_sec=60.0)
