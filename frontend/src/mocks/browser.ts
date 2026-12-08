import { setupWorker } from 'msw/browser'
import { setFault, type MockFault } from './faults'
import { handlers } from './handlers'
import { simulateEventNow } from './handlers/alarms'

export const worker = setupWorker(...handlers)

declare global {
  interface Window {
    /** Yalnızca geliştirmede: konsoldan `__mockSimulateEvent()` ile anında yeni olay. */
    __mockSimulateEvent?: () => string | null
    /** Yalnızca geliştirmede: `__mockFault('detector-down', true)` hata senaryosunu açar / kapatır. */
    __mockFault?: (fault: string, on: boolean) => MockFault[]
  }
}

if (import.meta.env.DEV) {
  window.__mockSimulateEvent = simulateEventNow
  window.__mockFault = setFault
}
