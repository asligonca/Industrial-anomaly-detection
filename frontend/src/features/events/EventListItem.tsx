import { eventSnapshotUrl } from '@/api/events'
import { CameraOffIcon } from '@/components/ui/icons'
import { SeverityBadge, StatusBadge } from '@/components/ui/Badge'
import { LinkButton } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { formatEventTime } from '@/lib/format'
import { cameraCode, eventTypeLabel } from '@/lib/labels'
import type { AnomalyEvent } from '@/types'
import { useState } from 'react'

/** Olaylar listesindeki tek kart: küçük görüntü, önem, saat, tür, kamera ve "İncele". */
export function EventListItem({ event }: { event: AnomalyEvent }) {
  const [imageFailed, setImageFailed] = useState(false)
  const snapshot = eventSnapshotUrl(event)
  const type = eventTypeLabel(event.type)
  const camera = `${cameraCode(event.camera_id)} · ${event.camera.name}`

  return (
    <li>
      <Card padding="none" className="flex items-center gap-4 py-3.5 pr-4 pl-3.5 sm:gap-5 sm:pr-5">
        {/* Görüntü yoksa ya da yüklenemezse koyu zeminde üstü çizili kamera; bilgi yazılarda var. */}
        <div className="h-[60px] w-24 flex-none grid place-items-center overflow-hidden text-zinc-500 rounded-control bg-zinc-800 sm:h-20 sm:w-[132px]">
          {snapshot && !imageFailed ? (
            <img
              src={snapshot}
              alt=""
              loading="lazy"
              onError={() => setImageFailed(true)}
              className="size-full object-cover"
            />
          ) : (
            <CameraOffIcon size={20} />
          )}
        </div>

        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <SeverityBadge severity={event.severity} />
            <time dateTime={event.created_at} className="font-mono text-[13px] text-zinc-500">
              {formatEventTime(new Date(event.created_at))}
            </time>
            <StatusBadge status={event.status} variant="dot" />
          </div>
          <div className="truncate text-[17px] font-semibold">{type}</div>
          <div className="truncate text-[13px] text-zinc-500">{camera}</div>
        </div>

        <LinkButton
          to={`/events/${event.id}`}
          variant="primary"
          aria-label={`${event.code} ${type} olayını incele`}
          className="flex-none"
        >
          İncele
        </LinkButton>
      </Card>
    </li>
  )
}
