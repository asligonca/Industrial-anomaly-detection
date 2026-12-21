import { cameraCheckLabels, cameraChecks } from '@/lib/labels'
import type { CameraCheck } from '@/types'
import { useId } from 'react'

interface CameraChecksFieldProps {
  value: CameraCheck[]
  onChange: (checks: CameraCheck[]) => void
  disabled?: boolean
}

/**
 * Kamerada çalışacak kontroller: "Baret" ve "Yelek" onay kutuları. En az biri seçili kalır:
 * tek işaretli kutu devre dışıdır, altında nedeni yazar. Ekleme penceresi ve kamera satırındaki
 * düzenleme aynı alanı kullanır.
 */
export function CameraChecksField({ value, onChange, disabled = false }: CameraChecksFieldProps) {
  const hintId = useId()
  const onlyOne = value.length === 1

  const toggle = (check: CameraCheck, checked: boolean) => {
    const next = checked ? [...value, check] : value.filter((c) => c !== check)
    // Sırayı ekrandakiyle aynı tut: ["helmet", "vest"].
    if (next.length > 0) onChange(cameraChecks.filter((c) => next.includes(c)))
  }

  return (
    <fieldset className="flex flex-col gap-1.5" aria-describedby={hintId}>
      <legend className="mb-1.5 text-[13px] text-zinc-500">Kontroller</legend>
      <div className="flex flex-wrap gap-x-5 gap-y-2">
        {cameraChecks.map((check) => {
          const checked = value.includes(check)
          return (
            <label
              key={check}
              className="flex items-center gap-2 text-sm has-disabled:text-zinc-500"
            >
              <input
                type="checkbox"
                name="checks"
                value={check}
                checked={checked}
                disabled={disabled || (checked && onlyOne)}
                onChange={(e) => toggle(check, e.target.checked)}
                className="size-4 accent-zinc-900"
              />
              {cameraCheckLabels[check]}
            </label>
          )
        })}
      </div>
      <p id={hintId} className="text-[12px] text-zinc-500">
        En az bir kontrol seçili olmalı.
      </p>
    </fieldset>
  )
}
