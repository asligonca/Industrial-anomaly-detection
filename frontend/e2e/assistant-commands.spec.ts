import { expect, test, type Page } from '@playwright/test'
import { parseAssistantCommand } from '../src/features/assistant/commands'
import { API, closeCreatedEvents, createEvent, eventStatus, login } from './support'

/** Asistan komutları: metin eşleştirme (tarayıcısız) ve gerçek backend'e karşı uygulanması. */

test.describe('komut eşleştirme', () => {
  const pages: [text: string, to: string][] = [
    ['Olaylar sayfasını aç', '/events'],
    ['Lütfen olayları göster.', '/events'],
    ['Olaylara git', '/events'],
    ['Kayıtları göster', '/records'],
    ['Kayıtlar sayfasını açar mısın?', '/records'],
    ['Canlı izlemeye dön', '/'],
    ['CANLI İZLEMEYE GERİ DÖN', '/'],
    ['Ana sayfaya dön', '/'],
    ['Ajan akışını aç', '/agents'],
    ['Kameralar ve bölgeler sayfasını aç', '/admin/cameras'],
    ['Kullanıcıları göster', '/admin/users'],
    ['Denetim kayıtlarını aç', '/admin/audit'],
  ]
  for (const [text, to] of pages) {
    test(`"${text}" -> ${to}`, () => {
      expect(parseAssistantCommand(text)).toEqual({ type: 'open_page', to })
    })
  }

  const cameras: [text: string, cameraId: number][] = [
    ["KAM-02'yi aç", 2],
    ['KAM-02’yi aç', 2],
    ['kam 2yi aç', 2],
    ['cam 02 yi aç', 2],
    ['Kamera ikiyi aç', 2],
    ['Kamera ihtiyaç', 2],
    ["Kamera 2'nin içine gir", 2],
    ['kam sıfır ikiyi göster', 2],
    ["KAM-03'ün görüntüsünü göster", 3],
    ["KAM-03'ün olayını aç", 3],
    ['Kamera dördü aç', 4],
    ['2. kamerayı aç', 2],
    ["2'nci kamerayı aç", 2],
    ['altıncı kamerayı aç', 6],
    ['6 numaralı kamerayı göster', 6],
    ['kamera on ikiyi aç', 12],
    ["KAM-10'u aç", 10],
  ]
  for (const [text, cameraId] of cameras) {
    test(`"${text}" -> kamera ${cameraId}`, () => {
      expect(parseAssistantCommand(text)).toEqual({ type: 'open_camera', cameraId })
    })
  }

  for (const text of ['Son olayı üstlen', 'En son alarmı üstlen', 'son olayı incelemeye al']) {
    test(`"${text}" -> üstlenme`, () => {
      expect(parseAssistantCommand(text)).toEqual({ type: 'claim_latest_event' })
    })
  }

  const questions = [
    'Son bir saatte kaç ihlal oldu?',
    'Hangi kameralar çevrimiçi?',
    'Baret mevzuatı nedir?',
    'Açık olayı kapat',
    'Kayıtlarda kaç ihlal var?',
    'Olaylar sayfasını açma',
    'Son olay nedir?',
    'Son olayı üstlenme',
    "KAM-02'de ne oldu?",
    "KAM-02'nin olaylarını göster",
    'Kamerayı aç',
    'Kamer',
    'Hangi kameraya ihtiyaç var?',
    '',
  ]
  for (const text of questions) {
    test(`"${text}" komut değil`, () => {
      expect(parseAssistantCommand(text)).toBeNull()
    })
  }
})

const conversation = (page: Page) => page.getByRole('log', { name: 'Konuşma' })

async function send(page: Page, text: string) {
  await page.getByLabel('Asistana sorun').fill(text)
  await page.getByLabel('Asistana sorun').press('Enter')
}

test.describe('komut uygulama', () => {
  let token = ''
  /** Backend'e giden asistan soruları; komutlarda boş kalmalı. */
  let queries: string[] = []

  /** Sahte ses tanıma `window.__say(ara, son)` ile sonuç verir; sesli yanıt kapalı (model inmesin). */
  async function openAssistant(page: Page, role: 'admin' | 'operator') {
    await page.addInitScript(() => {
      localStorage.setItem('assistant-voice', '{"state":{"voiceEnabled":false},"version":0}')
      class FakeRecognition {
        onresult: ((event: unknown) => void) | null = null
        onend: (() => void) | null = null
        start() {
          Object.assign(window, {
            __say: (...transcripts: string[]) => {
              for (const transcript of transcripts) {
                this.onresult?.({ results: [[{ transcript }]] })
              }
              this.onend?.()
            },
          })
        }
        stop() {
          this.onend?.()
        }
        abort() {}
      }
      Object.assign(window, {
        SpeechRecognition: FakeRecognition,
        webkitSpeechRecognition: FakeRecognition,
      })
    })
    queries = []
    await page.route(`${API}/assistant/query`, async (route) => {
      queries.push(route.request().postDataJSON().query)
      await route.fulfill({ json: { answer: 'Backend yanıtı', actions: [] } })
    })
    token = await login(page, role)
    await page.getByRole('button', { name: /asistan/i }).click()
    await expect(page.getByLabel('Asistana sorun')).toBeFocused()
  }

  test.afterEach(async ({ request }) => {
    await closeCreatedEvents(request, token)
  })

  test("sesle sayfa açılır, panel açık kalır, soru backend'e gider", async ({ page }) => {
    await openAssistant(page, 'operator')

    await page.getByRole('button', { name: 'Sesle sor' }).click()
    await page.evaluate(() =>
      // Chrome'daki gibi: önce yarım kelime, sonra cümlenin tamamı. Yalnızca sonuncusu uygulanır.
      (window as unknown as { __say: (...texts: string[]) => void }).__say(
        'Kayıt',
        'kayıtları göster',
      ),
    )
    await expect(page).toHaveURL('/records')
    await expect(conversation(page)).toContainText('Kayıtlar sayfası açıldı.')
    await expect(page.getByLabel('Asistana sorun')).toHaveValue('')

    await send(page, 'Canlı izlemeye dön')
    await expect(page).toHaveURL('/')
    expect(queries).toEqual([])

    await send(page, 'Kayıtlarda kaç ihlal var?')
    await expect(conversation(page)).toContainText('Backend yanıtı')
    await expect(page).toHaveURL('/')
    expect(queries).toEqual(['Kayıtlarda kaç ihlal var?'])
  })

  test('operatöre yönetici sayfası açılmaz', async ({ page }) => {
    await openAssistant(page, 'operator')
    await send(page, 'Kullanıcıları göster')
    await expect(conversation(page)).toContainText('yalnızca yöneticilere açık')
    await expect(page).toHaveURL('/')
  })

  test('kamera komutu: açık olayı varsa olaya, yoksa canlı izlemedeki karta gider', async ({
    page,
    request,
  }) => {
    await openAssistant(page, 'admin')
    // Kayıtlı veriye bağlı kalmasın: kamerada açık olay yokmuş gibi yanıt verilir.
    const cameraEvents = (url: URL) =>
      url.pathname === '/api/events' && url.searchParams.get('camera_id') === '2'
    await page.route(cameraEvents, (route) =>
      route.fulfill({ json: { items: [], total: 0, limit: 200, offset: 0 } }),
    )
    await send(page, 'Olaylar sayfasını aç')
    await expect(page).toHaveURL('/events')
    await send(page, "KAM-02'yi aç")
    await expect(page).toHaveURL('/')
    await expect(page.getByTestId('camera-focus')).toHaveCount(1)
    await expect(page.getByTestId('camera-focus').locator('..')).toContainText('KAM-02')
    await expect(conversation(page)).toContainText('KAM-02 kamerasında açık olay yok')
    await page.unroute(cameraEvents)

    // Yasak bölge kritik önemde: kameranın en önemli ve en yeni açık olayı bu olur.
    const event = await createEvent(request, { type: 'restricted_zone', cameraId: 2 })
    await send(page, "KAM-02'yi aç")
    await expect(page).toHaveURL(`/events/${event.id}`)
    await expect(conversation(page)).toContainText(`${event.code}, Yasak bölge`)

    await send(page, "KAM-999'u aç")
    await expect(conversation(page)).toContainText('KAM-999 kodlu kamera yok.')
    expect(queries).toEqual([])
  })

  test('"Son olayı üstlen" yalnızca onaylanınca kaydeder', async ({ page, request }) => {
    await openAssistant(page, 'operator')
    const event = await createEvent(request, { type: 'no_helmet', cameraId: 1 })

    await send(page, 'Son olayı üstlen')
    const approve = page.getByRole('button', { name: `${event.code}: İncelemeye al` })
    await expect(approve).toBeVisible()
    expect(await eventStatus(request, token, event.id)).toBe('new')

    await approve.click()
    await expect(conversation(page)).toContainText(`${event.code} incelemeye alındı.`)
    expect(await eventStatus(request, token, event.id)).toBe('reviewing')
    expect(queries).toEqual([])
  })
})
