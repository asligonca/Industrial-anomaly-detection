import { expect, test, type Page } from '@playwright/test'
import { textAfterWakeWord } from '../src/lib/speech/wakeWord'
import { API, login } from './support'

/** "Hey SENTRA": sözün tanınması (tarayıcısız) ve sahte ses tanımayla uyandırma akışı. */

test.describe('uyandırma sözü', () => {
  const heard: [text: string, rest: string][] = [
    ['Hey SENTRA', ''],
    ['hey sentra kayıtları göster', 'kayıtları göster'],
    ['Hey Sentra, KAM-02’yi aç', 'KAM-02’yi aç'],
    ['Hey Central olayları göster', 'olayları göster'],
    ['hey santral canlı izlemeye dön', 'canlı izlemeye dön'],
    ['hay santra', ''],
    ['hey sentıra', ''],
    ['hey sen tra', ''],
    ['tamam o zaman hey sentra son olayı üstlen', 'son olayı üstlen'],
  ]
  for (const [text, rest] of heard) {
    test(`"${text}" uyandırır`, () => expect(textAfterWakeWord(text)).toBe(rest))
  }

  for (const text of ['sentra', 'santrali ara', 'hey sen', 'hey santa', 'hey sentralize et', '']) {
    test(`"${text}" uyandırmaz`, () => expect(textAfterWakeWord(text)).toBeNull())
  }
})

/** Sahte ses tanımanın test ucu. Aynı anda en çok bir oturum açık olur (Chrome gibi). */
interface FakeMic {
  /** Açık oturum sürekli dinleme mi (uyandırma) yoksa düğme mi; kapalıysa `null`. */
  mode: () => 'wake' | 'button' | null
  /** Oturumun sonuç listesi: her öğe bir sonuç; `final` sonuncusunun kesinliği. */
  hear: (results: string[], final: boolean) => void
  end: (error?: string) => void
}

const mic = (page: Page) => ({
  mode: () => page.evaluate(() => (window as unknown as { __mic: FakeMic }).__mic.mode()),
  hear: (results: string[], final = true) =>
    page.evaluate(([r, f]) => (window as unknown as { __mic: FakeMic }).__mic.hear(r, f), [
      results,
      final,
    ] as const),
  end: (error?: string) =>
    page.evaluate((e) => (window as unknown as { __mic: FakeMic }).__mic.end(e), error),
})

const conversation = (page: Page) => page.getByRole('log', { name: 'Konuşma' })
const wakeSwitch = (page: Page) => page.getByRole('switch', { name: /Hey SENTRA/ })
const indicator = (page: Page) => page.getByText('Mikrofon açık · “Hey SENTRA”')
const assistantButton = (page: Page) =>
  page.getByRole('button', { name: 'Sesli asistan', exact: true })

test.describe('uyandırma akışı', () => {
  let queries: string[] = []

  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      // Sesli yanıt kapalı (model inmesin); sayfa yenilenince ayar ezilmesin.
      if (!localStorage.getItem('assistant-voice')) {
        localStorage.setItem('assistant-voice', '{"state":{"voiceEnabled":false},"version":0}')
      }
      let session: FakeRecognition | null = null
      const open = (next: FakeRecognition) => {
        session?.finish('aborted')
        session = next
      }
      class FakeRecognition {
        continuous = false
        onresult: ((event: unknown) => void) | null = null
        onerror: ((event: unknown) => void) | null = null
        onend: (() => void) | null = null
        start() {
          open(this)
        }
        stop() {
          this.finish()
        }
        abort() {
          this.finish('aborted')
        }
        finish(error?: string) {
          if (session !== this) return
          session = null
          setTimeout(() => {
            if (error) this.onerror?.({ error })
            this.onend?.()
          })
        }
      }
      const fakeMic: FakeMic = {
        mode: () => (session ? (session.continuous ? 'wake' : 'button') : null),
        hear: (results, final) =>
          session?.onresult?.({
            resultIndex: results.length - 1,
            results: results.map((transcript, i) =>
              Object.assign([{ transcript }], { isFinal: final || i < results.length - 1 }),
            ),
          }),
        end: (error) => session?.finish(error),
      }
      Object.assign(window, {
        __mic: fakeMic,
        SpeechRecognition: FakeRecognition,
        webkitSpeechRecognition: FakeRecognition,
      })
    })
    queries = []
    await page.route(`${API}/assistant/query`, async (route) => {
      queries.push(route.request().postDataJSON().query)
      await route.fulfill({ json: { answer: 'Backend yanıtı', actions: [] } })
    })
    await login(page, 'operator')
  })

  /** Anahtarı açar, paneli kapatır; uyandırma dinlemesi başlamış olur. */
  async function enable(page: Page) {
    await assistantButton(page).click()
    await wakeSwitch(page).click()
    await page.getByRole('button', { name: 'Asistanı kapat' }).click()
    await expect(indicator(page)).toBeVisible()
    await expect.poll(mic(page).mode).toBe('wake')
  }

  test('varsayılan kapalı; açılınca tek nefeste komut paneli açıp uygular', async ({ page }) => {
    await assistantButton(page).click()
    await expect(wakeSwitch(page)).not.toBeChecked()
    expect(await mic(page).mode()).toBeNull()
    await page.getByRole('button', { name: 'Asistanı kapat' }).click()
    await enable(page)

    // Söz geçmeyen konuşma hiçbir şey yapmaz.
    await mic(page).hear(['kayıtları göster'])
    await mic(page).hear(['kayıtları göster', 'hey sentra kay'], false)
    await expect(conversation(page)).toContainText('Dinleniyor… kay')
    await mic(page).hear(['kayıtları göster', 'Hey SENTRA kayıtları göster'])
    await expect(page).toHaveURL('/records')
    await expect(conversation(page)).toContainText('Kayıtlar sayfası açıldı.')
    await expect(conversation(page).getByText('Siz: kayıtları göster')).toHaveCount(1)
    expect(queries).toEqual([])

    // Yeniden söz bekler; eski metin yeni komuta karışmaz.
    await expect.poll(mic(page).mode).toBe('wake')
    await mic(page).hear(['hey central olayları göster'])
    await expect(page).toHaveURL('/events')
  })

  test('söz ve komut ayrı söylenir, arada oturum kapansa da komut kaybolmaz', async ({ page }) => {
    await enable(page)
    await mic(page).hear(['Hey'])
    await mic(page).hear(['Hey', 'SENTRA'])
    await expect(conversation(page)).toContainText('Dinleniyor…')

    await mic(page).end('no-speech')
    await expect.poll(mic(page).mode).toBe('wake')
    // Ara sonuç: tamamlanmadan gönderilmez.
    await mic(page).hear(['Kayıt'], false)
    await mic(page).hear(['Kayıtlarda kaç ihlal var?'])
    await expect(conversation(page)).toContainText('Backend yanıtı')
    expect(queries).toEqual(['Kayıtlarda kaç ihlal var?'])
  })

  test('komut söylenmezse beklemeye döner, soru gitmez', async ({ page }) => {
    await enable(page)
    await mic(page).hear(['hey sentra'])
    await expect(conversation(page)).toContainText('Dinleniyor…')
    await expect(conversation(page)).not.toContainText('Dinleniyor…', { timeout: 10_000 })
    await expect.poll(mic(page).mode).toBe('wake')
    expect(queries).toEqual([])
  })

  test('mikrofon düğmesi önceliklidir; bitince söz yeniden beklenir', async ({ page }) => {
    await enable(page)
    await assistantButton(page).click()
    await page.getByRole('button', { name: 'Sesle sor' }).click()
    await expect.poll(mic(page).mode).toBe('button')
    await expect(indicator(page)).toBeHidden()
    // Uyandırma dinlemesinin yeniden açılma süresinden uzun: düğmenin oturumunu kesmemeli.
    await page.waitForTimeout(600)
    expect(await mic(page).mode()).toBe('button')

    await mic(page).hear(['hey sentra kayıtları göster'])
    await mic(page).end()
    await expect(page).toHaveURL('/records')
    await expect.poll(mic(page).mode).toBe('wake')
  })

  test('mikrofon izni yoksa ayar kapanır ve nedeni yazar', async ({ page }) => {
    await assistantButton(page).click()
    await wakeSwitch(page).click()
    await expect.poll(mic(page).mode).toBe('wake')
    await mic(page).end('not-allowed')
    await expect(wakeSwitch(page)).not.toBeChecked()
    await expect(page.getByRole('alert')).toContainText('Mikrofon izni verilmedi')
    await expect(indicator(page)).toBeHidden()
    expect(await mic(page).mode()).toBeNull()
  })

  test('ayar yenileyince kalır, çıkışta kapanır', async ({ page }) => {
    await enable(page)
    await page.reload()
    await expect(indicator(page)).toBeVisible()

    await page.getByRole('button', { name: 'Çıkış' }).click()
    await expect(page).toHaveURL(/\/login/)
    expect(await mic(page).mode()).toBeNull()
    await login(page, 'operator')
    await expect(assistantButton(page)).toBeVisible()
    await expect(indicator(page)).toBeHidden()
  })
})
