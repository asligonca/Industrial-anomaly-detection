import { expect, test, type Page } from '@playwright/test'
import { closeCreatedEvents, createEvent, E2E_MODEL, eventStatus, login } from './support'

/**
 * Olay akışı, gerçek backend'e karşı: olayı dedektör gibi `POST /internal/events` açar,
 * arayüz listeden detaya gider ve durumu değiştirir. Her test kendi olayını açar.
 */

const statusActions = (page: Page) =>
  page.getByRole('button', {
    name: /^(Üstlen|İncelemeyi bırak|Yanlış alarm|Olayı kapat|Yeniden aç)$/,
  })

const history = (page: Page) =>
  page
    .locator('div')
    .filter({ has: page.getByRole('heading', { name: 'Durum geçmişi' }) })
    .last()

/** Geçmiş satırı "Açık → İnceleniyor"; ekran okuyucu için arada gizli "durumundan" yazar. */
const transition = (from: string, to: string) => new RegExp(`${from}\\s*→\\s*durumundan\\s*${to}`)

test.describe('olaylar', () => {
  let token = ''

  test.beforeEach(async ({ page }) => {
    token = await login(page, 'admin')
  })

  test.afterEach(async ({ request }) => {
    await closeCreatedEvents(request, token)
  })

  test('Olaylar listesinde "İncele" olay detayını açar', async ({ page, request }) => {
    const event = await createEvent(request, { type: 'no_vest', cameraId: 2 })

    await page.goto('/events')
    const inspect = page.getByRole('link', { name: `${event.code} Yelek yok olayını incele` })
    await expect(inspect).toBeVisible()
    await inspect.click()

    await expect(page).toHaveURL(`/events/${event.id}`)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(
      `Yelek yok · ${event.camera.name}`,
    )
    await expect(page.getByRole('navigation', { name: 'Konum' })).toContainText(event.code)
    await expect(page.getByText(E2E_MODEL)).toBeVisible()
    await expect(page.getByRole('definition').filter({ hasText: 'KAM-02' })).toBeVisible()
    await expect(page.getByText('Açık', { exact: true }).first()).toBeVisible()
    await expect(statusActions(page)).toHaveText(['Üstlen', 'Yanlış alarm', 'Olayı kapat'])
    await expect(page.getByText('Henüz durum değişikliği yok.')).toBeVisible()

    // Konum çubuğundaki "Olaylar" listeye döner.
    await page
      .getByRole('navigation', { name: 'Konum' })
      .getByRole('link', { name: 'Olaylar' })
      .click()
    await expect(page).toHaveURL('/events')
  })

  test('Üstlen, İncelemeyi bırak ve notlu kapatma durum geçmişine yazılır', async ({
    page,
    request,
  }) => {
    const event = await createEvent(request, { type: 'no_helmet', cameraId: 1 })
    await page.goto(`/events/${event.id}`)

    await page.getByRole('button', { name: 'Üstlen' }).click()
    await expect(statusActions(page)).toHaveText([
      'İncelemeyi bırak',
      'Yanlış alarm',
      'Olayı kapat',
    ])
    await expect(history(page)).toContainText(transition('Açık', 'İnceleniyor'))
    await expect(history(page)).toContainText('admin')
    expect(await eventStatus(request, token, event.id)).toBe('reviewing')

    await page.getByRole('button', { name: 'İncelemeyi bırak' }).click()
    await expect(statusActions(page)).toHaveText(['Üstlen', 'Yanlış alarm', 'Olayı kapat'])
    expect(await eventStatus(request, token, event.id)).toBe('new')

    const note = `e2e kapatma notu ${Date.now()}`
    await page.getByLabel('Durum notu (isteğe bağlı)').fill(note)
    await page.getByRole('button', { name: 'Olayı kapat' }).click()
    await expect(statusActions(page)).toHaveText(['Yeniden aç'])
    await expect(page.getByText('Kapandı', { exact: true }).first()).toBeVisible()
    await expect(history(page)).toContainText(transition('Açık', 'Kapandı'))
    await expect(history(page)).toContainText(note)
    await expect(page.getByLabel('Durum notu (isteğe bağlı)')).toHaveValue('')
    expect(await eventStatus(request, token, event.id)).toBe('confirmed')

    // Kapalı olayda önerilen aksiyonlar tıklanamaz; olay açık listeden düşer.
    await expect(page.getByRole('button', { name: 'Bildir' })).toBeDisabled()
    await page.goto('/events')
    await expect(page.getByRole('heading', { name: 'Olaylar', level: 1 })).toBeVisible()
    await expect(page.getByRole('link', { name: new RegExp(`^${event.code} `) })).toHaveCount(0)
  })

  test('Yanlış alarm denen olay "Yeniden aç" ile incelemeye döner', async ({ page, request }) => {
    const event = await createEvent(request, { type: 'restricted_zone', cameraId: 3 })
    await page.goto(`/events/${event.id}`)
    await expect(page.getByText('KRİTİK').first()).toBeVisible()

    await page.getByRole('button', { name: 'Yanlış alarm' }).click()
    await expect(statusActions(page)).toHaveText(['Yeniden aç'])
    expect(await eventStatus(request, token, event.id)).toBe('false_alarm')

    await page.getByRole('button', { name: 'Yeniden aç' }).click()
    await expect(statusActions(page)).toHaveText([
      'İncelemeyi bırak',
      'Yanlış alarm',
      'Olayı kapat',
    ])
    await expect(history(page)).toContainText(transition('Yanlış alarm', 'İnceleniyor'))
    expect(await eventStatus(request, token, event.id)).toBe('reviewing')
  })

  test('önerilen aksiyon "İşaretlendi" olur, yenileyince kalır ve backend\'e istek gitmez', async ({
    page,
    request,
  }) => {
    const event = await createEvent(request)
    await page.goto(`/events/${event.id}`)
    await expect(page.getByText('Temsili: sisteme istek gönderilmez.')).toBeVisible()

    const writes: string[] = []
    page.on('request', (req) => {
      if (req.url().includes('/api/') && req.method() !== 'GET') writes.push(req.url())
    })
    await page.getByRole('button', { name: 'Bildir' }).click()
    await expect(
      page.getByRole('button', { name: 'Bölge sorumlusunu bilgilendir: İşaretlendi' }),
    ).toBeDisabled()
    await page.getByRole('button', { name: 'Anons et' }).click()
    await expect(
      page.getByRole('button', { name: 'Sahaya sesli anons yap: İşaretlendi' }),
    ).toBeDisabled()
    expect(writes).toEqual([])

    await page.reload()
    await expect(
      page.getByRole('button', { name: 'Bölge sorumlusunu bilgilendir: İşaretlendi' }),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'Kilitle' })).toBeEnabled()
  })

  test('canlı alarm: yeni olay bildirimi çıkar ve "Aç" detaya götürür', async ({
    page,
    request,
  }) => {
    await page.goto('/events')
    await expect(page.getByText('Canlı', { exact: true })).toBeVisible()

    const event = await createEvent(request, { type: 'no_vest', cameraId: 3 })
    const toast = page
      .getByRole('region', { name: 'Bildirimler' })
      .getByRole('listitem')
      .filter({ hasText: `Yeni olay · ${event.code}` })
    await expect(toast).toBeVisible()
    await expect(toast).toContainText(`Yelek yok · ${event.camera.name}`)
    // Liste sayfayı yenilemeden güncellenir.
    await expect(
      page.getByRole('link', { name: `${event.code} Yelek yok olayını incele` }),
    ).toBeVisible()

    await toast.getByRole('link', { name: 'Aç' }).click()
    await expect(page).toHaveURL(`/events/${event.id}`)
  })

  test('karesi olmayan olayda "Bu olay için kayıtlı kare yok" yazar', async ({ page, request }) => {
    // Testin açtığı olaylar dedektör gibi gelir ama kare göndermez.
    const event = await createEvent(request)
    await page.goto(`/events/${event.id}`)
    await expect(page.getByText('Bu olay için kayıtlı kare yok')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Tekrar dene' })).toHaveCount(0)
  })

  test('olmayan olay "Olay bulunamadı" gösterir', async ({ page }) => {
    await page.goto('/events/99999999')
    await expect(page.getByText('Olay bulunamadı')).toBeVisible()
    await page.getByRole('link', { name: 'Olaylara dön' }).click()
    await expect(page).toHaveURL('/events')
  })
})
