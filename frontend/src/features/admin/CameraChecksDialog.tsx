import { useUpdateCamera } from '@/api/hooks/useUpdateCamera'
import { Button } from '@/components/ui/Button'
import { Dialog } from '@/components/ui/Dialog'
import type { Camera, CameraCheck } from '@/types'
import { useState } from 'react'
import { CameraChecksField } from './CameraChecksField'

interface CameraChecksDialogProps {
  /** Kontrolleri düzenlenen kamera; `null` ise pencere kapalı. */
  camera: Camera | null
  onClose: () => void
}

/** Kamera satırından açılan "Kontroller" penceresi: Baret / Yelek seçimi `PATCH` ile kaydedilir. */
export function CameraChecksDialog({ camera, onClose }: CameraChecksDialogProps) {
  return (
    <Dialog
      open={camera !== null}
      onClose={onClose}
      title={camera ? `${camera.code} kontrolleri` : 'Kontroller'}
      description="Dedektör bu kamerada yalnızca seçilen kontrolleri çalıştırır."
    >
      {camera?.checks && <ChecksForm camera={camera} initial={camera.checks} onDone={onClose} />}
    </Dialog>
  )
}

interface ChecksFormProps {
  camera: Camera
  initial: CameraCheck[]
  onDone: () => void
}

function ChecksForm({ camera, initial, onDone }: ChecksFormProps) {
  const update = useUpdateCamera()
  const [checks, setChecks] = useState(initial)
  const unchanged = checks.join() === initial.join()

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (unchanged) return onDone()
        update.mutate({ id: camera.id, checks }, { onSuccess: onDone })
      }}
      className="flex flex-col gap-4"
    >
      <CameraChecksField value={checks} onChange={setChecks} disabled={update.isPending} />

      {update.isError && (
        <p role="alert" className="text-[13px] text-danger">
          Kaydedilemedi: {update.error.message}
        </p>
      )}

      <div className="flex justify-end gap-2 pt-1">
        <Button variant="secondary" size="md" onClick={onDone}>
          Vazgeç
        </Button>
        <Button type="submit" size="md" disabled={update.isPending} data-autofocus>
          {update.isPending ? 'Kaydediliyor…' : 'Kaydet'}
        </Button>
      </div>
    </form>
  )
}
