import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

/** Backend API'si (`VITE_API_URL` varsayılanı). */
const API = 'http://localhost:8000/api'

/**
 * Dedektörün canlı akışı yerine sabit bir kamera karesi. Bölge çizimi kamera görüntüsü ister;
 * akışı dedektör sağlar ve testte dedektör çalışmaz. Yalnızca bu adres değiştirilir, giriş,
 * kamera ve bölge uçları gerçek backend'den gelir.
 */
const CAMERA_FRAME = readFileSync(
  fileURLToPath(new URL('../public/assets/cam-1.png', import.meta.url)),
)

/** Seed'deki demo admin (`backend/app/scripts/seed.py`). Dönen değer: erişim token'ı. */
async function loginAsAdmin(page: Page): Promise<string> {
  await page.goto('/login')
  await page
    .locator('button', { hasText: /^Admin$/ })
    .first()
    .click()
  await page.getByLabel('Kullanıcı adı').fill('admin')
  await page.getByLabel('Parola').fill('admin1234')
  const loginResponse = page.waitForResponse(
    (res) => res.url().endsWith('/auth/login') && res.request().method() === 'POST',
  )
  await page.getByRole('button', { name: /giriş/i }).click()
  const { access_token } = await (await loginResponse).json()
  await expect(page).not.toHaveURL(/\/login/)
  return access_token
}

const zoneForm = (page: Page) => page.getByRole('form', { name: 'Bölge ekle' })

/** Çizim alanı görüntü yüklenince açılır; kutunun 0–1 noktasını sayfa koordinatına çevirir. */
async function drawingArea(page: Page) {
  const canvas = page.getByTestId('zone-canvas')
  await expect(page.getByText(/köşe ekleyin/)).toBeVisible({ timeout: 15_000 })
  await canvas.scrollIntoViewIfNeeded()
  const box = await canvas.boundingBox()
  if (!box) throw new Error('zone-canvas kutusu yok')
  return (x: number, y: number) => [box.x + box.width * x, box.y + box.height * y] as const
}

test.describe('bölge çizimi', () => {
  let token = ''
  /** Testin eklediği bölgeler: test sonunda backend'den silinir. */
  const createdZoneIds: number[] = []

  test.beforeEach(async ({ page }) => {
    await page.route('**/api/cameras/*/stream**', (route) =>
      route.fulfill({ status: 200, contentType: 'image/png', body: CAMERA_FRAME }),
    )
    token = await loginAsAdmin(page)
    await page.goto('/admin/cameras')
  })

  test.afterEach(async ({ request }) => {
    while (createdZoneIds.length > 0) {
      const id = createdZoneIds.pop()
      await request.delete(`${API}/zones/${id}`, {
        headers: { Authorization: `Bearer ${token}` },
      })
    }
  })

  test('çizim tamamlanmadan bölge eklenmez', async ({ page }) => {
    await page.getByLabel('Bölge adı').fill('Çizimsiz')
    await zoneForm(page).getByRole('button', { name: 'Ekle', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('Bölgeyi kamera görüntüsü üzerinde çizin')
  })

  test("çizilen çokgen backend'e 0–1 koordinatlarla kaydedilir ve listede görünür", async ({
    page,
  }) => {
    const at = await drawingArea(page)
    const name = `E2E yasak alan ${Date.now()}`
    await page.getByLabel('Bölge adı').fill(name)
    await page.getByLabel('Kural tipi').selectOption('restricted')

    const corners: [number, number][] = [
      [0.2, 0.25],
      [0.6, 0.2],
      [0.55, 0.7],
      [0.25, 0.65],
    ]
    for (const [x, y] of corners) {
      await page.mouse.click(...at(x, y))
    }
    await expect(page.getByText('4 nokta, en az 3')).toBeVisible()

    // İlk noktaya tıklamak çokgeni kapatır.
    await page.mouse.click(...at(corners[0][0], corners[0][1]))
    await expect(page.getByText(/Bölge çizildi: 4 köşe/)).toBeVisible()

    const responsePromise = page.waitForResponse(
      (res) => res.request().method() === 'POST' && res.url().endsWith('/zones'),
    )
    await zoneForm(page).getByRole('button', { name: 'Ekle', exact: true }).click()
    const response = await responsePromise
    expect(response.status()).toBe(201)
    const zone = await response.json()
    createdZoneIds.push(zone.id)

    expect(zone).toMatchObject({ name, rule_type: 'restricted', is_active: true })
    // Piksel → 0–1 dönüşümü yuvarlar: köşeler tıklanan noktaya yakın olmalı (tam eşitlik değil).
    expect(zone.polygon).toHaveLength(corners.length)
    zone.polygon.forEach(([x, y]: [number, number], i: number) => {
      expect(x).toBeGreaterThanOrEqual(0)
      expect(x).toBeLessThanOrEqual(1)
      expect(Math.abs(x - corners[i][0])).toBeLessThan(0.01)
      expect(Math.abs(y - corners[i][1])).toBeLessThan(0.01)
    })

    // Liste yenilenir: yeni bölge satırı ve çizim alanında "Bu kameradaki bölgeler" altında.
    await expect(page.getByRole('button', { name: `${name} bölgesini sil` })).toBeVisible()
    await expect(page.getByText(/Bu kameradaki bölgeler:/)).toContainText(name)
    // Form temizlenir: sıradaki bölge baştan çizilir.
    await expect(page.getByText('0 nokta, en az 3')).toBeVisible()
  })

  test('yeniden çiz ve geri al düğmeleri köşeleri yönetir', async ({ page }) => {
    const at = await drawingArea(page)
    await page.mouse.click(...at(0.3, 0.3))
    await page.mouse.click(...at(0.5, 0.3))
    await expect(page.getByText('2 nokta, en az 3')).toBeVisible()

    await page.getByRole('button', { name: 'Son noktayı geri al' }).click()
    await expect(page.getByText('1 nokta, en az 3')).toBeVisible()

    await page.getByRole('button', { name: 'Yeniden çiz' }).click()
    await expect(page.getByText('0 nokta, en az 3')).toBeVisible()
  })

  test('kamera değişince çizim sıfırlanır', async ({ page }) => {
    const at = await drawingArea(page)
    await page.mouse.click(...at(0.3, 0.3))
    await expect(page.getByText('1 nokta, en az 3')).toBeVisible()

    await zoneForm(page).getByLabel('Kamera').selectOption({ index: 1 })
    await expect(page.getByText('0 nokta, en az 3')).toBeVisible({ timeout: 15_000 })
  })
})
