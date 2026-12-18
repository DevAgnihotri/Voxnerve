"""Step 23 - CUSTOMER HISTORY memory: an LRU cache in front of the customer lookup.
The same customer often writes again within minutes. OrderedDict gives O(1) get/put and "move to end" = most recently used.
When the cache is full, the least recently used customer is dropped.
Entries can be invalidated (after a refund, the profile may have changed).
"""
from __future__ import annotations

from collections import OrderedDict


class LRUCache:
    def __init__(self, capacity: int = 256) -> None:
        self.capacity, self._d = capacity, OrderedDict()
        self.hits = self.misses = 0

    def get(self, key):
        if key in self._d:
            self._d.move_to_end(key)                  # now the most recently used
            self.hits += 1
            return self._d[key]
        self.misses += 1
        return None

    def put(self, key, value) -> None:
        self._d[key] = value
        self._d.move_to_end(key)
        if len(self._d) > self.capacity:
            self._d.popitem(last=False)               # drop the least recently used (front of the dict)

    def invalidate(self, key) -> None:
        self._d.pop(key, None)

    def __len__(self) -> int:
        return len(self._d)
