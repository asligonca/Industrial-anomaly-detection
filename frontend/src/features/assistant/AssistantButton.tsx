import { IconButton } from '@/components/ui/Button'
import { MicIcon } from '@/components/ui/icons'
import type { Ref } from 'react'
import { ASSISTANT_PANEL_ID } from './constants'

interface AssistantButtonProps {
  open: boolean
  onToggle: () => void
  /** Mikrofon "Hey SENTRA" için açık: kullanıcı bunu panel kapalıyken de görür. */
  wakeWordListening: boolean
  ref?: Ref<HTMLButtonElement>
}

/** Sağ altta sabit sesli asistan düğmesi. Paneli açar / kapatır. */
export function AssistantButton({ open, onToggle, wakeWordListening, ref }: AssistantButtonProps) {
  return (
    <div className="pointer-events-none fixed right-6 bottom-6 z-30 flex items-center gap-3">
      {wakeWordListening && (
        <p className="flex items-center gap-2 rounded-full border border-zinc-200 bg-white px-3 py-1.5 text-xs text-zinc-700 shadow-float">
          <span aria-hidden className="size-2 rounded-full bg-danger motion-safe:animate-pulse" />
          Mikrofon açık · “Hey SENTRA”
        </p>
      )}
      <IconButton
        ref={ref}
        onClick={onToggle}
        label="Sesli asistan"
        aria-expanded={open}
        aria-controls={open ? ASSISTANT_PANEL_ID : undefined}
        variant="round"
        size="xl"
        className="pointer-events-auto shadow-float"
      >
        <MicIcon size={22} />
      </IconButton>
    </div>
  )
}
