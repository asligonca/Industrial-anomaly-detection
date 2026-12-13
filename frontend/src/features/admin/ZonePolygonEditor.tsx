import { cameraFrameUrl } from '@/api/cameras'
import { Button } from '@/components/ui/Button'
import { ruleTypeLabels } from '@/lib/labels'
import type { Point, Zone } from '@/types'
import { useState, type MouseEvent, type SyntheticEvent } from 'react'

/** İlk noktaya bu kadar piksel içine tıklanırsa çokgen kapanır (en az 3 köşe varsa). */
const CLOSE_RADIUS_PX = 12

/** Çizilen çokgen: beyaz; tamamlanınca dolgulu. Yasaklı bölgeler kırmızı, diğerleri mavi. */
const DRAFT_COLOR = '#ffffff'
const RESTRICTED_COLOR = '#d92d33'
const OTHER_ZONE_COLOR = '#60a5fa'

const clamp01 = (n: number) => Math.min(1, Math.max(0, n))
const round4 = (n: number) => Math.round(n * 10_000) / 10_000
const toSvgPoints = (points: Point[]) => points.map(([x, y]) => `${x},${y}`).join(' ')

interface ZonePolygonEditorProps {
  cameraId: number
  /** Akış istenebilir mi: kamera pasif ya da çevrimdışıysa görüntü yoktur, çizim yapılamaz. */
  streamable: boolean
  /** Bu kameranın mevcut (aktif) bölgeleri: görüntünün üstünde yarı saydam çizilir. */
  zones: Zone[]
  /** Çizilmekte olan köşeler (`completed` iken kapanmış çokgen). */
  points: Point[]
  completed: boolean
  onAddPoint: (point: Point) => void
  onComplete: () => void
  onUndo: () => void
  onReset: () => void
}

/**
 * Bölge çizim alanı: kamera görüntüsünün üstüne tıklayarak köşe eklenir. Koordinatlar görüntü
 * boyutuna göre 0–1 arasıdır, (0,0) sol üst. Kutu, görüntünün en-boy oranında çizilir; böylece
 * kutunun kenarları görüntünün kenarlarıdır ve tıklama koordinatı doğrudan 0–1'e çevrilir.
 * `key={cameraId}` ile kamera değişince görüntü durumu sıfırlanır.
 */
export function ZonePolygonEditor({
  cameraId,
  streamable,
  zones,
  points,
  completed,
  onAddPoint,
  onComplete,
  onUndo,
  onReset,
}: ZonePolygonEditorProps) {
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null)
  const [failed, setFailed] = useState(false)
  // Her deneme yeni bir <img> açar (key); tarayıcı adresi yeniden ister.
  const [attempt, setAttempt] = useState(0)

  const ready = streamable && !failed && natural !== null

  function handleClick(e: MouseEvent<HTMLDivElement>) {
    if (!ready || completed) return
    const rect = e.currentTarget.getBoundingClientRect()
    const x = clamp01((e.clientX - rect.left) / rect.width)
    const y = clamp01((e.clientY - rect.top) / rect.height)
    const first = points[0]
    if (first && points.length >= 3) {
      const dx = (x - first[0]) * rect.width
      const dy = (y - first[1]) * rect.height
      if (Math.hypot(dx, dy) <= CLOSE_RADIUS_PX) {
        onComplete()
        return
      }
    }
    onAddPoint([round4(x), round4(y)])
  }

  function handleLoad(e: SyntheticEvent<HTMLImageElement>) {
    const { naturalWidth, naturalHeight } = e.currentTarget
    if (naturalWidth > 0 && naturalHeight > 0) {
      setNatural({ w: naturalWidth, h: naturalHeight })
    } else {
      setFailed(true)
    }
  }

  let status: string
  if (!streamable) {
    status =
      'Bu kamerada görüntü yok (pasif, çevrimdışı ya da dedektöre ulaşılamıyor). Bölge çizmek için görüntü gerekir.'
  } else if (failed) {
    status = 'Görüntü alınamadı.'
  } else if (!natural) {
    status = 'Görüntü yükleniyor…'
  } else if (completed) {
    status = `Bölge çizildi: ${points.length} köşe. Baştan çizmek için "Yeniden çiz".`
  } else {
    status = `Görüntüye tıklayarak köşe ekleyin (${points.length} nokta, en az 3). İlk noktaya tıklayarak ya da "Tamamla" ile bitirin.`
  }

  const existingLabel = zones.length > 0

  return (
    <div className="flex flex-col gap-2.5">
      <div
        className="relative w-full max-w-[560px] select-none overflow-hidden rounded-control bg-zinc-800"
        style={{ aspectRatio: natural ? `${natural.w} / ${natural.h}` : '16 / 9' }}
        onClick={handleClick}
        role="presentation"
        data-testid="zone-canvas"
      >
        {streamable && !failed && (
          <img
            key={attempt}
            src={cameraFrameUrl(cameraId)}
            alt=""
            draggable={false}
            onLoad={handleLoad}
            onError={() => setFailed(true)}
            className="pointer-events-none absolute inset-0 size-full object-contain"
          />
        )}

        {!ready && (
          <div className="absolute inset-0 grid place-items-center p-4 text-center text-sm text-zinc-300">
            {status}
          </div>
        )}

        {ready && (
          <svg
            viewBox="0 0 1 1"
            preserveAspectRatio="none"
            aria-hidden
            className="pointer-events-none absolute inset-0 size-full"
          >
            {zones.map((zone) => {
              const color = zone.rule_type === 'restricted' ? RESTRICTED_COLOR : OTHER_ZONE_COLOR
              return (
                <polygon
                  key={zone.id}
                  points={toSvgPoints(zone.polygon)}
                  fill={color}
                  fillOpacity={0.25}
                  stroke={color}
                  strokeOpacity={0.9}
                  strokeWidth={2}
                  vectorEffect="non-scaling-stroke"
                />
              )
            })}

            {points.length > 0 &&
              (completed ? (
                <polygon
                  points={toSvgPoints(points)}
                  fill={DRAFT_COLOR}
                  fillOpacity={0.2}
                  stroke={DRAFT_COLOR}
                  strokeWidth={2}
                  vectorEffect="non-scaling-stroke"
                />
              ) : (
                <polyline
                  points={toSvgPoints(points)}
                  fill="none"
                  stroke={DRAFT_COLOR}
                  strokeWidth={2}
                  strokeDasharray="6 4"
                  vectorEffect="non-scaling-stroke"
                />
              ))}

            {!completed &&
              points.map(([x, y], i) => (
                <circle key={i} cx={x} cy={y} r={0.008} fill={DRAFT_COLOR} />
              ))}
          </svg>
        )}
      </div>

      {streamable && failed && (
        <div className="flex items-center gap-3">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setFailed(false)
              setNatural(null)
              setAttempt((n) => n + 1)
            }}
          >
            Yeniden dene
          </Button>
        </div>
      )}

      {ready && <p className="text-xs text-zinc-600">{status}</p>}

      {ready && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={onUndo}
            disabled={completed || points.length === 0}
          >
            Son noktayı geri al
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={onComplete}
            disabled={completed || points.length < 3}
          >
            Tamamla
          </Button>
          <Button variant="secondary" size="sm" onClick={onReset} disabled={points.length === 0}>
            Yeniden çiz
          </Button>
        </div>
      )}

      {existingLabel && (
        <p className="text-xs text-zinc-600">
          Bu kameradaki bölgeler:{' '}
          {zones.map((zone, i) => (
            <span key={zone.id}>
              {i > 0 && ', '}
              <span
                className="font-medium"
                style={{
                  color: zone.rule_type === 'restricted' ? RESTRICTED_COLOR : OTHER_ZONE_COLOR,
                }}
              >
                {zone.name}
              </span>{' '}
              ({ruleTypeLabels[zone.rule_type]})
            </span>
          ))}
        </p>
      )}
    </div>
  )
}
