import { cameraFrameUrl } from '@/api/cameras'
import { Badge } from '@/components/ui/Badge'
import { CameraOffIcon } from '@/components/ui/icons'
import { severityTones } from '@/components/ui/badgeTones'
import { cameraConnection } from '@/lib/cameraConnection'
import { cn } from '@/lib/cn'
import { cameraCode, eventTypeLabel, severityLabels } from '@/lib/labels'
import type { Camera } from '@/types'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { CameraClock } from './CameraClock'
import type { CameraHighlight } from './cameraHighlights'

/**
 * Görüntü yüklenemezse yeniden deneme aralığı. Dedektör 30 sn kare göndermezse akış biter;
 * backend birkaç saniye sonra yeniden istemeyi öneriyor.
 */
const FRAME_RETRY_MS = 5_000

/**
 * Kartın durumu. Pasif ve çevrimdışı (`online: false`) kamerada akış hiç istenmez. Durum
 * bilinmiyorsa (`online: null`) akış denenir; gelmezse dedektöre ulaşılamıyor demektir.
 * - `inactive`: kamera kapatılmış (`is_active: false`)
 * - `detector_down`: dedektör adresi yok ya da `/health`'e ulaşılamıyor (`online: null`)
 * - `waiting`: dedektör çalışıyor ama bu kameranın akışı yok; otomatik yeniden denenir
 * Rozet yalnızca kapalı / bağlantı yok der, ayrıntıyı ortadaki yazı verir. `/health` birkaç
 * saniye önbellekli olduğundan durum değişimi birkaç saniye gecikebilir.
 */
type FeedState = 'inactive' | 'detector_down' | 'waiting' | 'live'

const feedTexts: Record<FeedState, { badge: string; overlay: string | null }> = {
  inactive: { badge: 'KAPALI', overlay: 'Kamera kapalı' },
  detector_down: { badge: 'BAĞLANTI YOK', overlay: 'Dedektör bağlı değil' },
  waiting: { badge: 'BAĞLANTI YOK', overlay: 'Bağlantı bekleniyor…' },
  live: { badge: 'CANLI', overlay: null },
}

interface CameraTileProps {
  camera: Camera
  /** Kameradaki en önemli açık olay. Varsa kart vurgulanır ve olaya bağlantı olur. */
  highlight?: CameraHighlight
  /** Geniş ekrandaki büyük kart: kamera adı daha büyük yazılır. Izgara yeri `className` ile. */
  featured?: boolean
  /** Seçili grupta değil: yerinde kalır ama soluk görünür. */
  dimmed?: boolean
  /** Verilirse kart ekrana kaydırılır ve kısa süre çerçevelenir; değer değişince yinelenir. */
  focusKey?: string
  /** Yalnızca ızgara yerleşimi (`lg:col-span-2` gibi). */
  className?: string
}

/** Canlı izleme ızgarasındaki tek kamera: görüntü, durum, saat ve varsa ihlal etiketi. */
export function CameraTile({
  camera,
  highlight,
  featured = false,
  dimmed = false,
  focusKey,
  className,
}: CameraTileProps) {
  const [frameFailed, setFrameFailed] = useState(false)
  // Her deneme yeni bir <img> açar (key), tarayıcı adresi yeniden ister.
  const [attempt, setAttempt] = useState(0)

  const connection = cameraConnection(camera)
  // Pasif ya da çevrimdışı kamerada akış istenmez (backend zaten 404 döner).
  const streamable = connection === 'online' || connection === 'unknown'

  // Bağlantı durumu değişince (kamera açıldı, dedektör döndü) eski hata taşınmasın; hata varsa
  // akış hemen yeniden istenir (yoksa hata vermiş <img> "CANLI" altında kalırdı). Çalışan akışa
  // dokunulmaz. React'in "prop değişince state sıfırla" kalıbı: render sırasında, efekt olmadan.
  const [prevConnection, setPrevConnection] = useState(connection)
  if (prevConnection !== connection) {
    setPrevConnection(connection)
    if (frameFailed) {
      setFrameFailed(false)
      setAttempt((n) => n + 1)
    }
  }

  // Görüntü gelmediyse bir süre sonra yeniden dene; bağlantı dönünce kart kendiliğinden canlanır.
  useEffect(() => {
    if (!frameFailed || !streamable) return
    const timer = setTimeout(() => {
      setFrameFailed(false)
      setAttempt((n) => n + 1)
    }, FRAME_RETRY_MS)
    return () => clearTimeout(timer)
  }, [frameFailed, streamable])

  const feed: FeedState =
    connection === 'inactive'
      ? 'inactive'
      : connection === 'offline'
        ? 'waiting'
        : !frameFailed
          ? 'live'
          : connection === 'unknown'
            ? 'detector_down'
            : 'waiting'
  const live = feed === 'live'
  const texts = feedTexts[feed]
  const code = cameraCode(camera.id)

  const content = (
    <>
      {focusKey !== undefined && <FocusFrame key={focusKey} />}
      {streamable && (
        <img
          key={attempt}
          src={cameraFrameUrl(camera.id)}
          alt=""
          onError={() => setFrameFailed(true)}
          className="absolute inset-0 size-full object-cover"
        />
      )}
      {/* Üst ve alt yazılar görüntünün üstünde okunsun diye koyu geçiş. */}
      <div
        aria-hidden
        className="absolute inset-x-0 top-0 h-[30%] bg-linear-to-b from-zinc-900/80 to-transparent"
      />
      <div
        aria-hidden
        className="absolute inset-x-0 bottom-0 h-[32%] bg-linear-to-t from-zinc-900/75 to-transparent"
      />

      {texts.overlay && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-zinc-900/82 text-sm text-zinc-200">
          <span className="text-zinc-400">
            <CameraOffIcon size={24} />
          </span>
          {texts.overlay}
        </div>
      )}

      <div className="absolute top-3 left-4 max-w-[calc(100%-8rem)]">
        <div className="font-mono text-xs font-medium text-camera-code">{code}</div>
        <div
          className={cn(
            'mt-0.5 truncate text-[15px] font-semibold text-white',
            featured && 'lg:text-xl',
          )}
        >
          {camera.name}
        </div>
      </div>

      <div className="absolute top-3 right-3 flex h-[26px] items-center gap-1.5 rounded-badge bg-zinc-900/85 px-2.5 font-mono text-xs text-white">
        <span
          aria-hidden
          className={cn('size-[7px] rounded-full', live ? 'bg-danger' : 'bg-zinc-400')}
        />
        {texts.badge}
      </div>

      {live && (
        <div className="absolute bottom-3 left-4">
          <CameraClock />
        </div>
      )}

      {/* Kamera kapalı olsa da açık ihlal görünür kalır. */}
      {highlight && (
        <div className="absolute right-3 bottom-2.5">
          <Badge size="lg" tone={severityTones[highlight.event.severity]}>
            {eventTypeLabel(highlight.event.type)}
            {highlight.others > 0 && ` +${highlight.others}`}
          </Badge>
        </div>
      )}
    </>
  )

  const tileClass = cn(
    'relative min-h-0 overflow-hidden rounded-card border-2 bg-zinc-800 transition-opacity',
    highlight ? 'border-warn' : 'border-transparent',
    dimmed && 'opacity-30',
    className,
  )
  // Soluk kart görsel olarak geri planda; ekran okuyucu da bunu duysun.
  const filterNote = dimmed ? ' (filtre dışında)' : ''

  if (!highlight) {
    return (
      <div className={tileClass} aria-label={`${code} ${camera.name}${filterNote}`} role="group">
        {content}
      </div>
    )
  }

  const { event, others } = highlight
  const label =
    `${code} ${camera.name}${filterNote}: ` +
    `${eventTypeLabel(event.type)}, ${severityLabels[event.severity]}` +
    (others > 0 ? `, ${others} açık olay daha` : '') +
    '. Olayı aç.'

  return (
    <Link to={`/events/${event.id}`} aria-label={label} className={tileClass}>
      {content}
    </Link>
  )
}

/** Asistanın gösterdiği kartın geçici çerçevesi. Eklenince kartı ekrana kaydırır. */
function FocusFrame() {
  const ref = useRef<HTMLSpanElement>(null)

  // Süslü parantez şart: yeni Chrome'da `scrollIntoView` Promise döner, React onu temizlik sanır.
  useEffect(() => {
    ref.current?.scrollIntoView({ block: 'center' })
  }, [])

  return (
    <span
      ref={ref}
      aria-hidden
      data-testid="camera-focus"
      className="pointer-events-none absolute inset-0 z-10 animate-camera-focus rounded-[14px] border-4 border-white opacity-0"
    />
  )
}
