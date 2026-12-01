"""Canlı alarm yayını: kaydedilen ya da durumu değişen olayı açık WebSocket'lere iletir.

Tek süreçli, bellek içi yayın. Birden çok uvicorn worker'ı (`--workers N`) ya da birden çok
sunucu kapsam dışıdır: her süreç yalnızca kendi bağlantılarına yayın yapar, başka worker'daki
panel mesajı almaz. O durumda Redis pub/sub gibi süreçler arası bir katman gerekir.

Yayın beklemez: `publish` mesajı her bağlantının kendi kuyruğuna bırakır ve döner. Mesajı
istemciye her bağlantının kendi görevi gönderir; yavaş ya da kopmuş bir istemci diğerlerini
bekletmez. Kuyruğu dolan bağlantı kapatılmak üzere işaretlenir (`overflowed`).
"""

import asyncio
import logging
import threading
from typing import Any, Literal

from app.schemas.event import EventRead

log = logging.getLogger(__name__)

AlarmMessageType = Literal["event.created", "event.updated"]

CLIENT_QUEUE_SIZE = 100
"""Bir bağlantının gönderilmeyi bekleyen en fazla mesaj sayısı; aşılırsa bağlantı kapatılır."""


class AlarmSubscriber:
    """Bir WebSocket bağlantısının mesaj kuyruğu.

    Kuyruk ve olay nesnesi bağlantının event loop'una aittir; yalnızca o loop'tan kullanılır.
    Başka thread'ler `AlarmBroadcaster.publish` üzerinden `call_soon_threadsafe` ile yazar.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, queue_size: int) -> None:
        self.loop = loop
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=queue_size)
        self.overflowed = asyncio.Event()

    def offer(self, message: dict[str, Any]) -> None:
        """Mesajı kuyruğa koyar; kuyruk doluysa bağlantıyı kapatılacak diye işaretler."""
        if self.overflowed.is_set():
            return
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            self.overflowed.set()


class AlarmBroadcaster:
    """Açık alarm bağlantılarının listesi ve onlara yayın. Thread-safe."""

    def __init__(self, queue_size: int = CLIENT_QUEUE_SIZE) -> None:
        self._queue_size = queue_size
        self._subscribers: set[AlarmSubscriber] = set()
        self._lock = threading.Lock()

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def subscribe(self) -> AlarmSubscriber:
        """Çalışan event loop'ta yeni abone açar; WebSocket ucundan çağrılır."""
        subscriber = AlarmSubscriber(asyncio.get_running_loop(), self._queue_size)
        with self._lock:
            self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: AlarmSubscriber) -> None:
        with self._lock:
            self._subscribers.discard(subscriber)

    def publish(self, message_type: AlarmMessageType, event: EventRead) -> None:
        """`{"type", "data"}` mesajını bütün abonelerin kuyruğuna bırakır; beklemez.

        Herhangi bir thread'den çağrılabilir (senkron uçlar thread havuzunda çalışır).
        Loop'u kapanmış abone listeden çıkarılır. Commit'ten sonra çağrılmalıdır: geri alınan
        işlem için mesaj gitmesin.
        """
        message = {"type": message_type, "data": event.model_dump(mode="json")}
        with self._lock:
            subscribers = list(self._subscribers)
        for subscriber in subscribers:
            try:
                subscriber.loop.call_soon_threadsafe(subscriber.offer, message)
            except RuntimeError:
                log.debug("Loop'u kapanmış alarm bağlantısı listeden çıkarıldı")
                self.unsubscribe(subscriber)


alarm_broadcaster = AlarmBroadcaster()
