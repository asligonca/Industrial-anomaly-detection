import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/cn'
import { assistantActions } from '@/lib/eventRules'
import { eventCode } from '@/lib/labels'
import type { AssistantMessage, AssistantProposal, ProposalRef } from '@/store/assistant'

interface AssistantMessageItemProps {
  message: AssistantMessage
  onApprove: (ref: ProposalRef, proposal: AssistantProposal) => void
  onDismiss: (ref: ProposalRef) => void
}

/** Konuşma balonu: asistan solda gri, kullanıcı sağda koyu. Öneri varsa altında onay düğmeleri. */
export function AssistantMessageItem({ message, onApprove, onDismiss }: AssistantMessageItemProps) {
  const fromUser = message.from === 'user'

  return (
    <li
      className={cn(
        'max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm leading-normal',
        fromUser ? 'self-end bg-zinc-900 text-white' : 'self-start bg-zinc-100 text-zinc-900',
      )}
    >
      <span className="sr-only">{fromUser ? 'Siz: ' : 'Asistan: '}</span>
      {/* Model yanıtı satır sonlu gelir (madde listesi, paragraf): satırlar korunur. */}
      <span className="whitespace-pre-line">{message.text}</span>
      {message.proposals.map((proposal, index) => (
        <ProposalControls
          key={index}
          proposal={proposal}
          onApprove={() => onApprove({ messageId: message.id, index }, proposal)}
          onDismiss={() => onDismiss({ messageId: message.id, index })}
        />
      ))}
    </li>
  )
}

interface ProposalControlsProps {
  proposal: AssistantProposal
  onApprove: () => void
  onDismiss: () => void
}

/** Öneri yalnızca onaylanınca uygulanır. Kayıt sürerken odak düğmede kalsın: `aria-disabled`. */
function ProposalControls({ proposal, onApprove, onDismiss }: ProposalControlsProps) {
  const action = assistantActions[proposal.type]
  const code = eventCode(proposal.event_id)

  if (proposal.state === 'done') {
    return <p className="mt-2 text-xs text-zinc-500">{`${code} ${action.done}.`}</p>
  }
  if (proposal.state === 'dismissed') {
    return <p className="mt-2 text-xs text-zinc-500">Öneri uygulanmadı.</p>
  }
  if (proposal.state === 'stale') {
    return (
      <p role="status" className="mt-2 text-xs text-zinc-500">
        {`${code} durumu bu arada değişmiş; öneri uygulanmadı.`}
      </p>
    )
  }

  const saving = proposal.state === 'saving'
  const failed = proposal.state === 'failed'
  return (
    <div className="mt-2.5 flex flex-wrap items-center gap-2">
      {failed && (
        <p role="alert" className="w-full text-xs text-danger">
          {`${code} kaydedilemedi.`}
        </p>
      )}
      <Button
        size="sm"
        aria-disabled={saving || undefined}
        onClick={() => {
          if (!saving) onApprove()
        }}
        aria-label={
          saving ? `${code}: kaydediliyor` : `${code}: ${failed ? 'tekrar dene' : action.label}`
        }
      >
        {saving ? 'Kaydediliyor…' : failed ? 'Tekrar dene' : action.label}
      </Button>
      <Button
        size="sm"
        variant="secondary"
        aria-disabled={saving || undefined}
        onClick={() => {
          if (!saving) onDismiss()
        }}
      >
        Vazgeç
      </Button>
    </div>
  )
}
