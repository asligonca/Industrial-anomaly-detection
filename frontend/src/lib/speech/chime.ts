/** "Dinliyorum" sesi: kısa, yükselen iki nota. Ses çalınamazsa sessizce geçer. */
export function playChime() {
  try {
    const context = new AudioContext()
    const gain = context.createGain()
    gain.gain.value = 0.08
    gain.connect(context.destination)
    for (const [index, frequency] of [660, 880].entries()) {
      const oscillator = context.createOscillator()
      oscillator.frequency.value = frequency
      oscillator.connect(gain)
      oscillator.start(context.currentTime + index * 0.09)
      oscillator.stop(context.currentTime + index * 0.09 + 0.08)
    }
    setTimeout(() => void context.close(), 500)
  } catch {
    // Ses yoksa panelin açılması yeterli.
  }
}
