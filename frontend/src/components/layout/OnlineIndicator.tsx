import { useCameras } from '@/api/hooks/useCameras'
import { cameraConnection } from '@/lib/cameraConnection'

/**
 * "N/M kamera çevrimiçi": N dedektörün çevrimiçi bildirdiği kamera (`online: true`), M tüm kameralar.
 * Dedektöre ulaşılamıyorsa (aktif kameraların durumu bilinmiyor) sayı yerine "–" yazılır;
 * kameralar çevrimdışı sayılmaz. Hata olursa gizlenir; menü ve sayfalar etkilenmez.
 */
export function OnlineIndicator() {
  const { data: cameras, isError } = useCameras()
  if (isError) return null

  const connections = cameras?.map(cameraConnection)
  const total = connections?.length
  const active = connections?.filter((c) => c !== 'inactive') ?? []
  const unknown = active.length > 0 && active.every((c) => c === 'unknown')
  const online = unknown ? undefined : connections?.filter((c) => c === 'online').length
  // Yükleniyor ya da durum bilinmiyor: gri. Hepsi çevrimiçi: yeşil. Biri bile değilse
  // (ya da kamera yoksa): turuncu.
  const allOnline = total !== undefined && total > 0 && online === total
  const dot = online === undefined ? 'bg-zinc-300' : allOnline ? 'bg-ok' : 'bg-warn'

  return (
    <div
      title={unknown ? 'Dedektöre ulaşılamıyor; kamera durumu bilinmiyor' : undefined}
      className="flex h-[34px] items-center gap-2 whitespace-nowrap rounded-full border border-zinc-200 px-3 text-[13px] text-zinc-600 max-sm:px-2.5"
    >
      <span aria-hidden className={`size-[7px] rounded-full ${dot}`} />
      {online ?? '–'}/{total ?? '–'}
      {/* Telefonda yalnızca "5/6"; açıklama ekran okuyucuya kalır. */}
      <span className="max-sm:sr-only">
        {unknown ? 'kamera durumu bilinmiyor' : 'kamera çevrimiçi'}
      </span>
    </div>
  )
}
