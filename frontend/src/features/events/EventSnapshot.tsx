import { eventSnapshotUrl } from '@/api/events'
import { Button } from '@/components/ui/Button'
import { CameraOffIcon } from '@/components/ui/icons'
import { formatDateTime } from '@/lib/format'
import { cameraCode, eventTypeLabel } from '@/lib/labels'
import type { AnomalyEvent, BBox } from '@/types'
import { useState, type CSSProperties } from 'react'

const clamp = (v: number) => Math.min(1, Math.max(0, v))
const percent = (v: number) => `${(v * 100).toFixed(2)}%`

/** [x1, y1, x2, y2] (0–1) -> görüntü üstünde mutlak konumlu kutu. Ters köşeler de düzelir. */
function bboxStyle([x1, y1, x2, y2]: BBox): CSSProperties {
  const left = clamp(Math.min(x1, x2))
  const top = clamp(Math.min(y1, y2))
  return {
    left: percent(left),
    top: percent(top),
    width: percent(clamp(Math.max(x1, x2)) - left),
    height: percent(clamp(Math.max(y1, y2)) - top),
  }
}

/**
 * Olay anındaki kare ve tespit kutusu. Görüntü kendi en-boy oranıyla çizilir (kırpılmaz);
 * böylece normalize `bbox` doğru yere düşer.
 */
export function EventSnapshot({ event }: { event: AnomalyEvent }) {
  const cameraName = event.camera.name
  const [failed, setFailed] = useState(false)
  // "Tekrar dene" her seferinde yeni bir <img> açar (key), tarayıcı adresi yeniden ister.
  const [attempt, setAttempt] = useState(0)
  const type = eventTypeLabel(event.type)
  const src = eventSnapshotUrl(event)

  return (
    <figure className="relative overflow-hidden rounded-card bg-zinc-800">
      {/* Karesiz olayın nedeni (dedektör göndermedi, yazılamadı, 30 gün sonra silindi) backend'de
          ayrılmıyor; bu yüzden metin neden söylemez. Kare var ama gelmiyorsa yeniden denenebilir. */}
      {!src || failed ? (
        <div className="flex aspect-video flex-col items-center justify-center gap-2.5 text-sm text-zinc-300">
          <span className="text-zinc-400">
            <CameraOffIcon size={28} />
          </span>
          {src ? 'Kare yüklenemedi' : 'Bu olay için kayıtlı kare yok'}
          {src && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setFailed(false)
                setAttempt((n) => n + 1)
              }}
            >
              Tekrar dene
            </Button>
          )}
        </div>
      ) : (
        <div className="relative">
          <img
            key={attempt}
            src={src}
            alt={`${type} tespiti, ${cameraName}`}
            onError={() => setFailed(true)}
            className="block h-auto w-full"
          />
          <div
            aria-hidden
            className="absolute rounded-sm border-2 border-warn"
            style={bboxStyle(event.bbox)}
          />
        </div>
      )}

      <figcaption className="pointer-events-none absolute inset-x-0 top-0 flex justify-between gap-4 bg-linear-to-b from-zinc-900/80 to-transparent px-[18px] pt-3.5 pb-6">
        <div className="min-w-0">
          <div className="font-mono text-xs text-camera-code">{cameraCode(event.camera_id)}</div>
          <div className="truncate text-base font-semibold text-white">{cameraName}</div>
        </div>
        <time dateTime={event.created_at} className="flex-none font-mono text-xs text-zinc-200">
          {formatDateTime(new Date(event.created_at))}
        </time>
      </figcaption>
    </figure>
  )
}
