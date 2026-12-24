/** Canlı izlemeye `navigate('/', { state })` ile taşınan bilgi: gösterilecek kamera. */
export const cameraFocusState = (cameraId: number) => ({ focusCameraId: cameraId })

/** `location.state`'ten gösterilecek kamera; yoksa `null` (tipi bilinmez: elle daraltılır). */
export function focusedCameraId(state: unknown): number | null {
  if (typeof state !== 'object' || state === null || !('focusCameraId' in state)) return null
  return typeof state.focusCameraId === 'number' ? state.focusCameraId : null
}
