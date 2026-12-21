import { useUpdateCamera } from '@/api/hooks/useUpdateCamera'
import { Switch } from '@/components/ui/Switch'
import { cameraConnection, type CameraConnection } from '@/lib/cameraConnection'
import { cn } from '@/lib/cn'
import { cameraChecksLabel } from '@/lib/labels'
import type { Camera } from '@/types'
import { adminRowClass, inlineErrorClass } from './adminStyles'

/** Dedektöre göre bağlantı; pasif kamerada gösterilmez (anahtar zaten söyler). */
const connectionTexts: Record<
  Exclude<CameraConnection, 'inactive'>,
  { text: string; dot: string }
> = {
  online: { text: 'Çevrimiçi', dot: 'bg-ok' },
  offline: { text: 'Çevrimdışı', dot: 'bg-warn' },
  unknown: { text: 'Durum bilinmiyor', dot: 'bg-zinc-300' },
}

/**
 * Kamera satırı: kod, ad, bağlantı durumu ve kontroller (Baret / Baret + Yelek), yayın adresi ve
 * aktif / pasif anahtarı. Kontrol rozetine tıklayınca seçim penceresi açılır; backend `checks`
 * göndermiyorsa rozet çıkmaz. Anahtar
 * sunucuyu beklemeden kayar; kayıt başarısız olursa eski haline döner ve satırda hata yazar.
 * Dar ekranda bilgiler alt alta, anahtar sağda; geniş ekranda tasarımdaki dört sütun.
 */
interface CameraRowProps {
  camera: Camera
  /** Kontrol rozetine tıklanınca: pencere listede tek (`CameraSection`). */
  onEditChecks: (camera: Camera) => void
}

export function CameraRow({ camera, onEditChecks }: CameraRowProps) {
  const update = useUpdateCamera()
  // Kod ve maskeli adres (parola "***") backend'den gelir.
  const { code, stream_url: url } = camera
  const connection = cameraConnection(camera)
  const status = connection === 'inactive' ? null : connectionTexts[connection]
  const checks = camera.checks

  return (
    <li
      className={adminRowClass(
        'flex items-center gap-4 sm:grid sm:grid-cols-[80px_minmax(0,1fr)_minmax(0,1.3fr)_auto]',
      )}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-0.5 sm:contents">
        <span className="font-mono text-[12px] text-zinc-500">{code}</span>
        <span className="flex min-w-0 flex-col gap-0.5">
          <span className={cn('truncate font-medium', !camera.is_active && 'text-zinc-500')}>
            {camera.name}
          </span>
          {(status || checks) && (
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-zinc-500">
              {status && (
                <span className="flex items-center gap-1.5">
                  <span
                    aria-hidden
                    className={cn('size-[7px] flex-none rounded-full', status.dot)}
                  />
                  {status.text}
                </span>
              )}
              {checks && (
                <button
                  type="button"
                  onClick={() => onEditChecks(camera)}
                  aria-label={`${code} kontrolleri: ${cameraChecksLabel(checks)}. Düzenle`}
                  className="rounded-badge bg-zinc-100 px-2 py-[2px] text-[11px] font-semibold text-zinc-700 hover:bg-zinc-200"
                >
                  {cameraChecksLabel(checks)}
                </button>
              )}
            </span>
          )}
        </span>
        {url ? (
          <span title={url} className="truncate font-mono text-[12px] text-zinc-500">
            {url}
          </span>
        ) : (
          <span className="text-[12px] text-zinc-400">Yayın adresi yok</span>
        )}
      </div>
      <div className="flex flex-col items-end gap-1">
        <Switch
          checked={camera.is_active}
          busy={update.isPending}
          onCheckedChange={(isActive) => update.mutate({ id: camera.id, is_active: isActive })}
          aria-label={`${code} ${camera.name} yayını`}
        />
        {update.isError && (
          <p role="alert" title={update.error.message} className={inlineErrorClass}>
            Kaydedilemedi
          </p>
        )}
      </div>
    </li>
  )
}
