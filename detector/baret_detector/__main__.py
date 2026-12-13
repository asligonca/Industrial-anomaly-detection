"""Kullanım:  python -m baret_detector --config config.yaml [--show]"""

from __future__ import annotations

import argparse
import logging
import signal
import threading

from .config import load_config
from .pipeline import CameraWorker
from .sinks import build_sink
from .stream import StreamServer
from .zones import Zone, ZoneSource


def _show_loop(workers: list[CameraWorker], stop: threading.Event) -> None:
    """Her kamera için bir pencere. Ana thread'de çalışır; q / Esc ile durdurur."""
    import cv2

    while not stop.is_set() and any(w.is_alive() for w in workers):
        for w in workers:
            view = w.take_view()
            if view is not None:
                cv2.imshow(f"Kamera {w.cam.camera_id}", view)
        key = cv2.waitKey(15) & 0xFF
        if key in (ord("q"), 27):
            logging.getLogger("baret_detector").info("Pencereden durduruldu.")
            stop.set()
    cv2.destroyAllWindows()


def main() -> None:
    parser = argparse.ArgumentParser(description="Baret ihlal dedektörü")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--show", action="store_true",
                        help="Canlı pencerede kutuları ve ihlalleri göster (q / Esc: çıkış)")
    args = parser.parse_args()

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(threadName)s: %(message)s",
    )
    log = logging.getLogger("baret_detector")

    cfg = load_config(args.config)
    sink = build_sink(cfg.sink, cfg.snapshot.save_dir)
    stop = threading.Event()

    def _shutdown(*_):
        log.info("Durduruluyor...")
        stop.set()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    zone_source = None
    if cfg.zones.enabled:
        z = cfg.zones
        if z.source == "config":
            zone_source = ZoneSource(static=[Zone.from_dict(d) for d in z.definitions])
        else:
            zone_source = ZoneSource(url=z.url, api_key=cfg.sink.api_key, refresh_s=z.refresh_s)
            zone_source.start()

    workers = [CameraWorker(cam, cfg, sink, stop, show=args.show, zone_source=zone_source)
               for cam in cfg.cameras]
    for w in workers:
        w.start()

    server = None
    if cfg.stream.enabled:
        server = StreamServer(cfg.stream, workers)
        server.start()

    if args.show:
        _show_loop(workers, stop)

    # Thread'ler bitene kadar bekle (Ctrl+C sinyali bu sırada gelebilir).
    while any(w.is_alive() for w in workers):
        for w in workers:
            w.join(timeout=0.5)

    if server:
        server.stop()
    if zone_source:
        zone_source.stop()
    sink.close()
    log.info("Toplam olay: %d", sum(w.events_sent for w in workers))


if __name__ == "__main__":
    main()
