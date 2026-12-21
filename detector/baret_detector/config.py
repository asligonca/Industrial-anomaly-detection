"""YAML yapılandırmasını okur ve tipli nesnelere çevirir."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class ModelConfig:
    weights: str
    version: str                      # backend'e giden model_version
    imgsz: int = 640
    conf: float = 0.25
    iou: float = 0.5
    device: str | int | None = None   # None: varsa GPU, yoksa CPU
    tracker: str = "bytetrack.yaml"
    # Modelin sınıf adı -> backend'deki olay türü.
    # Yalnızca burada listelenen sınıflar ihlal sayılır.
    violation_classes: dict[str, str] = field(
        default_factory=lambda: {"no_helmet": "no_helmet"}
    )


@dataclass
class ViolationConfig:
    window_frames: int = 15     # son kaç kareye bakılacak
    min_hits: int = 10          # bu karelerin en az kaçında ihlal görülmeli
    forget_after_s: float = 5.0 # takip bu kadar süre görünmezse unutulur
    dedup_s: float = 30.0       # kaybolan kişi bu süre içinde aynı yerde yeni
    dedup_radius: float = 1.5   # track_id ile dönerse (kutu boyunun 1.5 katı) tekrar raporlanmaz


@dataclass
class CameraConfig:
    camera_id: int
    source: str                 # RTSP adresi, video dosyası veya webcam no ("0")
    vid_stride: int = 1         # her N karede bir işle
    loop: bool = False          # video dosyası bitince başa sar (test için)
    # Bu kamerada hangi kontroller çalışır: "helmet" (baret), "vest" (yelek).
    # Backend kamera başına seçimi gönderene kadar buradan okunur.
    checks: list[str] = field(default_factory=lambda: ["helmet"])


@dataclass
class SinkConfig:
    type: str = "jsonl"         # "jsonl" veya "http"
    path: str = "events.jsonl"  # jsonl için
    url: str | None = None      # http için: .../api/internal/events
    api_key: str | None = None
    timeout_s: float = 10.0
    max_retries: int = 3


@dataclass
class SnapshotConfig:
    enabled: bool = True
    max_width: int = 1280
    jpeg_quality: int = 80
    save_dir: str | None = None # doluysa kareler diske de yazılır


@dataclass
class StreamConfig:
    """Kutulu canlı MJPEG akışı (backend panele aktarır)."""
    enabled: bool = False
    host: str = "127.0.0.1"     # başka makineden erişilecekse "0.0.0.0"
    port: int = 8001
    api_key: str | None = None  # doluysa X-API-Key başlığı ya da ?key= gerekir
    max_width: int = 960
    jpeg_quality: int = 70
    max_fps: float = 15.0       # izleyici başına en fazla bu kadar kare


@dataclass
class ZonesConfig:
    """Yasaklı bölge ihlali (kişinin ayak noktası bölgedeyse olay)."""
    enabled: bool = False
    source: str = "backend"         # "backend": GET /api/internal/cameras, "config": aşağıdaki liste
    url: str | None = None          # boşsa sink.url'den türetilir (.../internal/cameras)
    refresh_s: float = 30.0         # backend'den bölgeleri yenileme aralığı
    person_weights: str = "yolo11s.pt"   # hazır COCO modeli, "person" sınıfı
    person_conf: float = 0.4
    person_imgsz: int = 640
    person_stride: int = 2          # kişi modeli her N karede bir çalışır (arada son kutular kullanılır)
    # source: config için: [{id, camera_id, name, polygon: [[x, y], ...], rule_type}]
    # id backend'deki bölge id'si olmalı, yoksa backend olayı 422 ile reddeder.
    definitions: list[dict] = field(default_factory=list)


@dataclass
class VestConfig:
    """Yelek ihlali (kişinin gövdesinde yelek kutusu yoksa olay).

    Yalnızca `checks` listesinde "vest" olan kameralarda çalışır. Kişi modeli ve
    ayarları `zones.person_*` alanlarından gelir (yasaklı bölgeyle ortak).
    """
    weights: str | None = None      # yelek modeli (sınıflar: vest, no_vest)
    version: str = "yolo11s-vest-v1"
    vest_class: str = "vest"
    conf: float = 0.25
    imgsz: int = 640
    min_person_height: float = 0.12   # kareye göre; daha küçük (uzak) kişiye karar verilmez


@dataclass
class AppConfig:
    model: ModelConfig
    cameras: list[CameraConfig]
    violation: ViolationConfig = field(default_factory=ViolationConfig)
    sink: SinkConfig = field(default_factory=SinkConfig)
    snapshot: SnapshotConfig = field(default_factory=SnapshotConfig)
    stream: StreamConfig = field(default_factory=StreamConfig)
    zones: ZonesConfig = field(default_factory=ZonesConfig)
    vest: VestConfig = field(default_factory=VestConfig)


CHECKS = {"helmet", "vest"}


def _expand_env(value):
    """'${BARET_API_KEY}' gibi değerleri ortam değişkeninden doldurur."""
    if isinstance(value, str):
        return os.path.expandvars(value)
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


def load_config(path: str | Path) -> AppConfig:
    raw = _expand_env(yaml.safe_load(Path(path).read_text(encoding="utf-8")))

    cameras = [CameraConfig(**c) for c in raw.get("cameras", [])]
    if not cameras:
        raise ValueError("Yapılandırmada en az bir kamera olmalı.")
    if len({c.camera_id for c in cameras}) != len(cameras):
        raise ValueError("camera_id değerleri benzersiz olmalı.")

    cfg = AppConfig(
        model=ModelConfig(**raw["model"]),
        cameras=cameras,
        violation=ViolationConfig(**raw.get("violation", {})),
        sink=SinkConfig(**raw.get("sink", {})),
        snapshot=SnapshotConfig(**raw.get("snapshot", {})),
        stream=StreamConfig(**raw.get("stream", {})),
        zones=ZonesConfig(**raw.get("zones", {})),
        vest=VestConfig(**raw.get("vest", {})),
    )
    # "${BARET_STREAM_KEY}" ortam değişkeni tanımlı değilse metin olduğu gibi kalır;
    # anahtarı sessizce kapatmak yerine dur.
    if cfg.stream.api_key and cfg.stream.api_key.startswith("${"):
        raise ValueError(f"stream.api_key için ortam değişkeni tanımlı değil: "
                         f"{cfg.stream.api_key}")

    v = cfg.violation
    if not 1 <= v.min_hits <= v.window_frames:
        raise ValueError("min_hits 1 ile window_frames arasında olmalı.")
    if cfg.sink.type == "http" and not (cfg.sink.url and cfg.sink.api_key):
        raise ValueError("http sink için url ve api_key gerekli.")

    for c in cameras:
        unknown = set(c.checks) - CHECKS
        if not c.checks:
            raise ValueError(f"Kamera {c.camera_id}: checks boş olamaz.")
        if unknown:
            raise ValueError(f"Kamera {c.camera_id}: bilinmeyen kontrol {sorted(unknown)}, "
                             f"geçerli olanlar: {sorted(CHECKS)}")
    if any("vest" in c.checks for c in cameras) and not cfg.vest.weights:
        raise ValueError("'vest' kontrolü olan kamera var ama vest.weights boş.")

    z = cfg.zones
    if z.person_stride < 1:
        raise ValueError("zones.person_stride en az 1 olmalı.")
    if z.enabled:
        if z.source not in ("backend", "config"):
            raise ValueError("zones.source 'backend' ya da 'config' olmalı.")
        if z.source == "backend" and not z.url:
            if not (cfg.sink.type == "http" and cfg.sink.url):
                raise ValueError("zones.source: backend için zones.url ya da http sink gerekli.")
            base = cfg.sink.url.rstrip("/")
            z.url = (base[: -len("/events")] if base.endswith("/events") else base) + "/cameras"
    return cfg
