"""Bounded, process-local session and rate-limit store for isolated staging.

Never use with multiple workers/replicas. Restart invalidates every session and
resets counters. No automatic fallback from Redis failures is permitted.
"""
from threading import Lock
from time import monotonic

from redis.exceptions import RedisError


class LocalStore:
    def __init__(self, capacity: int = 10000):
        self._entries = {}
        self._capacity = capacity
        self._lock = Lock()

    def _get(self, key, now):
        entry = self._entries.get(key)
        if entry is not None and entry[1] <= now:
            self._entries.pop(key, None)
            return None
        return entry

    def _put(self, key, value, expiry, now):
        if key not in self._entries and len(self._entries) >= self._capacity:
            for old_key, (_, end) in list(self._entries.items()):
                if end <= now:
                    del self._entries[old_key]
            if len(self._entries) >= self._capacity:
                raise RedisError("Local staging store capacity reached")
        self._entries[key] = (value, expiry)

    async def ping(self):
        return True

    async def aclose(self):
        pass

    async def set(self, key, value, *, ex):
        with self._lock:
            now = monotonic()
            self._get(key, now)
            self._put(key, value, now + int(ex), now)
        return True

    async def exists(self, key):
        with self._lock:
            return int(self._get(key, monotonic()) is not None)

    async def delete(self, key):
        with self._lock:
            return int(self._entries.pop(key, None) is not None)

    async def rotate(self, key, supplied, replacement, expiry):
        with self._lock:
            now = monotonic()
            entry = self._get(key, now)
            if entry is None or entry[0] != supplied:
                return 0
            self._put(key, replacement, now + int(expiry), now)
            return 1

    async def increment(self, key, window):
        with self._lock:
            now = monotonic()
            entry = self._get(key, now)
            count, expiry = (int(entry[0]) + 1, entry[1]) if entry else (1, now + window)
            self._put(key, count, expiry, now)
            return count, max(1, int(expiry - now))
