"""Kullanıcı başına istek hız sınırı."""

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Hashable


class SlidingWindowLimiter:
    """Kayan pencereli, bellek içi sayaç.

    Sayaçlar yalnızca bu süreçtedir: sunucu yeniden başlayınca sıfırlanır ve birden çok
    worker çalıştırılırsa her biri ayrı sayar. Backend tek süreç çalıştığı için yeterli;
    çoklu worker'da ortak bir depo (ör. Redis) gerekir. Reddedilen istek sayılmaz.
    """

    def __init__(
        self, window_seconds: float = 60.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.window_seconds = window_seconds
        self.clock = clock
        self._hits: dict[Hashable, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: Hashable, limit: int) -> int | None:
        """Sınır dolmadıysa isteği sayar ve `None` döner; dolduysa beklenecek saniyeyi döner."""
        with self._lock:
            now = self.clock()
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, math.ceil(hits[0] + self.window_seconds - now))
            hits.append(now)
            return None

    def reset(self) -> None:
        """Bütün sayaçları siler (testler için)."""
        with self._lock:
            self._hits.clear()


assistant_limiter = SlidingWindowLimiter()
