"""Saklama süresini aşan olay görüntülerini siler.

Kullanım (`backend/` içinde):
    python -m app.scripts.cleanup_snapshots [--days N] [--dry-run]

- `created_at`'i N günden eski olayların görüntü dosyası silinir ve `snapshot_path` NULL yapılır;
  olay kaydı silinmez.
- `MEDIA_DIR/snapshots` içinde hiçbir olaya bağlı olmayan ve 1 günden eski dosyalar da silinir.
- `--days` verilmezse `SNAPSHOT_RETENTION_DAYS` kullanılır; 0 = kapalı.
- Yalnızca `MEDIA_DIR/snapshots` altında çalışır; dışarı çıkan yollar atlanır.
- `--dry-run` hiçbir şeyi silmez, yalnızca ne silineceğini sayar.
"""

import argparse
import logging
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import AnomalyEvent
from app.models.enums import AuditAction
from app.services.audit import record_audit
from app.services.ingest import SNAPSHOT_SUBDIR

log = logging.getLogger(__name__)

ORPHAN_GRACE_SECONDS = 24 * 60 * 60


@dataclass
class CleanupResult:
    count: int = 0
    bytes: int = 0
    events: int = 0
    orphans: int = 0


def _resolve_inside(snapshots_root: Path, relative: str) -> Path | None:
    """DB'deki yolu `snapshots` klasörü içinde çözer; dışarı çıkıyorsa `None`.

    Karşılaştırma çözülmüş yollarla yapılır: `snapshots\\a.jpg` ile `snapshots/a.jpg` aynıdır.
    """
    try:
        candidate = (snapshots_root.parent / relative).resolve()
    except (OSError, ValueError):
        return None
    if not candidate.is_relative_to(snapshots_root):
        return None
    return candidate


def _remove(path: Path) -> int | None:
    """Dosyayı siler, boşalan bayt sayısını döner; dosya yoksa ya da silinemezse `None`."""
    try:
        size = path.stat().st_size
        path.unlink()
    except FileNotFoundError:
        return None
    except OSError:
        log.warning("Görüntü silinemedi: %s", path, exc_info=True)
        return None
    return size


def cleanup_snapshots(
    db: Session, days: int, dry_run: bool = False, now: datetime | None = None
) -> CleanupResult:
    """Eski olay görüntülerini ve bağsız dosyaları temizler. `days` 0 ise hiçbir şey yapmaz.

    Audit kaydını yazmaz; çağıran (`main`) yazar.
    """
    result = CleanupResult()
    if days <= 0:
        return result
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    snapshots_root = (Path(settings.media_dir).resolve() / SNAPSHOT_SUBDIR).resolve()

    referenced: set[Path] = set()
    for path in db.scalars(
        select(AnomalyEvent.snapshot_path).where(AnomalyEvent.snapshot_path.is_not(None))
    ):
        resolved = _resolve_inside(snapshots_root, path)
        if resolved is not None:
            referenced.add(resolved)

    old_events = db.scalars(
        select(AnomalyEvent).where(
            AnomalyEvent.snapshot_path.is_not(None), AnomalyEvent.created_at < cutoff
        )
    ).all()
    event_files: list[Path] = []
    for event in old_events:
        resolved = _resolve_inside(snapshots_root, event.snapshot_path)
        if resolved is None:
            continue
        event_files.append(resolved)
        if not dry_run:
            event.snapshot_path = None
    result.events = len(event_files)
    if not dry_run:
        db.commit()

    for path in event_files:
        if dry_run:
            if path.is_file():
                result.count += 1
                result.bytes += path.stat().st_size
        else:
            size = _remove(path)
            if size is not None:
                result.count += 1
                result.bytes += size

    if snapshots_root.is_dir():
        threshold = now.timestamp() - ORPHAN_GRACE_SECONDS
        for path in snapshots_root.rglob("*"):
            if not path.is_file() or path.resolve() in referenced:
                continue
            if not path.resolve().is_relative_to(snapshots_root):
                continue
            if path.stat().st_mtime >= threshold:
                continue
            size = path.stat().st_size if dry_run else _remove(path)
            if size is not None:
                result.count += 1
                result.bytes += size
                result.orphans += 1
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Saklama süresini aşan olay görüntülerini siler.")
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Saklama süresi (gün); verilmezse SNAPSHOT_RETENTION_DAYS. 0 = kapalı",
    )
    parser.add_argument("--dry-run", action="store_true", help="Silmeden ne silineceğini sayar")
    args = parser.parse_args()

    days = settings.snapshot_retention_days if args.days is None else args.days
    if days < 0:
        print("Hata: --days negatif olamaz.", file=sys.stderr)
        return 1
    if days == 0:
        print("Saklama süresi 0: temizlik kapalı, hiçbir şey yapılmadı.")
        return 0

    with SessionLocal() as db:
        result = cleanup_snapshots(db, days, dry_run=args.dry_run)
        if not args.dry_run and result.count > 0:
            record_audit(
                db,
                None,
                AuditAction.snapshots_cleaned,
                None,
                None,
                details={"count": result.count, "bytes": result.bytes, "days": days},
            )
            db.commit()

    if args.dry_run:
        outcome, freed = "silinecek", "boşalacak"
    else:
        outcome, freed = "silindi", "boşaldı"
    print(
        f"{result.count} dosya {outcome} ({result.events} olay görüntüsü, "
        f"{result.orphans} bağsız dosya), {result.bytes} bayt {freed}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
