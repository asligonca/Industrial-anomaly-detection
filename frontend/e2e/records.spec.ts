import { expect, test } from '@playwright/test'
import { closeCreatedEvents, createEvent, eventStatus, login } from './support'

/** Kayıtlar ekranı, gerçek backend'e karşı: filtre, arama, satırdan detay ve durum menüsü. */

test.describe('kayıtlar', () => {
  let token = ''

  test.beforeEach(async ({ page }) => {
    token = await login(page, 'admin')
  })

  test.afterEach(async ({ request }) => {
    await closeCreatedEvents(request, token)
  })

  test('"Yelek" filtresi yalnızca yelek olaylarını gösterir', async ({ page, request }) => {
    await createEvent(request, { type: 'no_vest', cameraId: 2 })
    await page.goto('/records')
    await expect(page.getByRole('heading', { name: 'Anomali kayıtları' })).toBeVisible()
    await expect(page.getByText('Yelek eksikliği')).toBeVisible()

    await page.getByRole('button', { name: 'Yelek', exact: true }).click()
    await expect(page).toHaveURL(/cat=vest/)
    const rows = page.getByRole('row').filter({ has: page.getByRole('cell') })
    await expect(rows.first()).toBeVisible()
    for (const row of await rows.all()) {
      await expect(row).toContainText('Yelek yok')
      await expect(row).not.toContainText('Baret yok')
      await expect(row).not.toContainText('Yasak bölge')
    }
  })

  test('olay numarasıyla arama, satırdaki "Aç" ve durum menüsü', async ({ page, request }) => {
    const event = await createEvent(request, { type: 'no_helmet', cameraId: 1 })
    await page.goto('/records')

    await page.getByLabel('Kayıtlarda ara (olay no, kamera veya tür)').fill(event.code)
    const row = page.getByRole('row').filter({ hasText: event.code })
    await expect(row).toHaveCount(1)
    await expect(row).toContainText('Baret yok')

    // Durum menüsünden "Üstlen": satır "İnceleniyor" olur, backend'e yazılır.
    await row.getByRole('button', { name: `${event.code} durumunu değiştir. Şu an: Açık` }).click()
    await page.getByRole('button', { name: 'Üstlen', exact: true }).click()
    await expect(
      row.getByRole('button', { name: `${event.code} durumunu değiştir. Şu an: İnceleniyor` }),
    ).toBeVisible()
    expect(await eventStatus(request, token, event.id)).toBe('reviewing')

    await row.getByRole('link', { name: `${event.code} Baret yok kaydını aç` }).click()
    await expect(page).toHaveURL(`/events/${event.id}`)
    await expect(page.getByRole('button', { name: 'İncelemeyi bırak' })).toBeVisible()
  })
})
