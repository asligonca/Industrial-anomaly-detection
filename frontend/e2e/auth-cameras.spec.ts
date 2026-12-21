import { expect, test } from '@playwright/test'
import { API, closeCreatedEvents, createEvent, login } from './support'
import type { APIRequestContext } from '@playwright/test'

/** Kameranın kontrolleri (`GET /cameras` listesinden; tek kamera ucu yok). */
async function cameraChecks(request: APIRequestContext, token: string, id: number) {
  const res = await request.get(`${API}/cameras?limit=200`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  const { items } = (await res.json()) as { items: { id: number; checks: string[] }[] }
  const camera = items.find((c) => c.id === id)
  if (!camera) throw new Error(`Kamera ${id} yok`)
  return camera.checks
}

/** Giriş, rol kısıtı ve kamera kontrolleri (Baret / Yelek), gerçek backend'e karşı. */

test.describe('giriş ve roller', () => {
  test('yanlış parola hata gösterir, giriş sayfasında kalır', async ({ page }) => {
    await page.goto('/login')
    await page.getByRole('tab', { name: 'Admin' }).click()
    await page.getByLabel('Kullanıcı adı').fill('admin')
    await page.getByLabel('Parola').fill('yanlis-parola')
    await page.getByRole('button', { name: /giriş yap/i }).click()
    await expect(page.getByText('Kullanıcı adı veya parola hatalı.')).toBeVisible()
    await expect(page).toHaveURL(/\/login/)
  })

  test('girişsiz korumalı sayfa girişe gider; çıkış yapınca yeniden kapanır', async ({ page }) => {
    await page.goto('/records')
    await expect(page).toHaveURL(/\/login/)

    await login(page, 'admin')
    await page.goto('/records')
    await expect(page.getByRole('heading', { name: 'Anomali kayıtları' })).toBeVisible()

    await page.getByRole('button', { name: 'Çıkış' }).click()
    await expect(page).toHaveURL(/\/login/)
    await page.goto('/records')
    await expect(page).toHaveURL(/\/login/)
  })

  test('üst bardaki SENTRA logosu ana sayfaya (Canlı izleme) götürür', async ({ page }) => {
    await login(page, 'admin')
    await page.goto('/records')
    await page.getByRole('link', { name: 'SENTRA ana sayfa' }).click()
    await expect(page).toHaveURL('/')
    await expect(page.getByRole('heading', { name: 'Canlı izleme' })).toBeVisible()
  })

  test('operatör yönetim menüsünü görmez, adresle girerse "Yetkiniz bulunmamaktadır"', async ({
    page,
    request,
  }) => {
    const token = await login(page, 'operator')
    const nav = page.getByRole('navigation', { name: 'Ana menü' })
    await expect(nav.getByRole('link', { name: 'Olaylar' })).toBeVisible()
    await expect(nav.getByRole('link', { name: 'Kameralar ve bölgeler' })).toHaveCount(0)
    await expect(nav.getByRole('link', { name: 'Kullanıcılar' })).toHaveCount(0)

    await page.goto('/admin/cameras')
    await expect(page.getByText('Yetkiniz bulunmamaktadır')).toBeVisible()

    // Operatör olayı üstlenebilir.
    const event = await createEvent(request)
    await page.goto(`/events/${event.id}`)
    await page.getByRole('button', { name: 'Üstlen' }).click()
    await expect(page.getByRole('button', { name: 'İncelemeyi bırak' })).toBeVisible()
    await closeCreatedEvents(request, token)
  })
})

test.describe('kamera kontrolleri', () => {
  let token = ''
  /** Testin değiştirdiği kameranın eski kontrolleri: test sonunda geri yazılır. */
  let restore: { id: number; checks: string[] } | null = null

  test.beforeEach(async ({ page }) => {
    token = await login(page, 'admin')
    await page.goto('/admin/cameras')
  })

  test.afterEach(async ({ request }) => {
    if (!restore) return
    await request.patch(`${API}/cameras/${restore.id}`, {
      headers: { Authorization: `Bearer ${token}` },
      data: { checks: restore.checks },
    })
    restore = null
  })

  test('rozetten kontroller değişir, kaydedilir; son kutu kaldırılamaz', async ({
    page,
    request,
  }) => {
    const headers = { Authorization: `Bearer ${token}` }
    restore = { id: 1, checks: await cameraChecks(request, token, 1) }
    // Başlangıç: yalnızca baret.
    await request.patch(`${API}/cameras/1`, { headers, data: { checks: ['helmet'] } })
    await page.reload()

    await page.getByRole('button', { name: 'KAM-01 kontrolleri: Baret. Düzenle' }).click()
    const dialog = page.getByRole('dialog', { name: 'KAM-01 kontrolleri' })
    await expect(dialog.getByRole('checkbox', { name: 'Baret' })).toBeChecked()
    await expect(dialog.getByRole('checkbox', { name: 'Baret' })).toBeDisabled()
    await expect(dialog.getByText('En az bir kontrol seçili olmalı.')).toBeVisible()

    await dialog.getByRole('checkbox', { name: 'Yelek' }).check()
    await expect(dialog.getByRole('checkbox', { name: 'Baret' })).toBeEnabled()
    await dialog.getByRole('checkbox', { name: 'Baret' }).uncheck()
    await expect(dialog.getByRole('checkbox', { name: 'Yelek' })).toBeDisabled()
    await dialog.getByRole('button', { name: 'Kaydet' }).click()

    await expect(dialog).toBeHidden()
    await expect(
      page.getByRole('button', { name: 'KAM-01 kontrolleri: Yelek. Düzenle' }),
    ).toBeVisible()
    expect(await cameraChecks(request, token, 1)).toEqual(['vest'])
  })

  test('kamera ekle penceresinde yalnızca "Baret" işaretli gelir', async ({ page }) => {
    await page.getByRole('button', { name: 'Kamera ekle' }).click()
    const dialog = page.getByRole('dialog', { name: 'Kamera ekle' })
    await expect(dialog.getByRole('checkbox', { name: 'Baret' })).toBeChecked()
    await expect(dialog.getByRole('checkbox', { name: 'Baret' })).toBeDisabled()
    await expect(dialog.getByRole('checkbox', { name: 'Yelek' })).not.toBeChecked()
    await dialog.getByRole('button', { name: 'Vazgeç' }).click()
    await expect(dialog).toBeHidden()
  })
})
