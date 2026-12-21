import { expect, type APIRequestContext, type Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

/** Backend API'si (`VITE_API_URL` varsayılanı). */
export const API = 'http://localhost:8000/api'

export type Role = 'admin' | 'operator'

/** Seed'deki demo hesaplar (`backend/app/scripts/seed.py`). */
const accounts: Record<Role, { tab: string; username: string; password: string }> = {
  admin: { tab: 'Admin', username: 'admin', password: 'admin1234' },
  operator: { tab: 'Operatör', username: 'operator', password: 'operator1234' },
}

/** Giriş ekranından giriş yapar; dönen değer erişim token'ı (API ile temizlik için). */
export async function login(page: Page, role: Role): Promise<string> {
  const account = accounts[role]
  await page.goto('/login')
  await page.getByRole('tab', { name: account.tab }).click()
  await page.getByLabel('Kullanıcı adı').fill(account.username)
  await page.getByLabel('Parola').fill(account.password)
  const loginResponse = page.waitForResponse(
    (res) => res.url().endsWith('/auth/login') && res.request().method() === 'POST',
  )
  await page.getByRole('button', { name: /giriş yap/i }).click()
  const { access_token } = await (await loginResponse).json()
  await expect(page).not.toHaveURL(/\/login/)
  return access_token
}

/**
 * Dedektörün anahtarı (`X-API-Key`). Önce ortam değişkeni (`E2E_INTERNAL_API_KEY`), yoksa
 * `backend/.env`'deki `INTERNAL_API_KEY`. Testler olayı dedektör gibi `POST /internal/events`
 * ile açar; dedektörün çalışması gerekmez.
 */
function internalApiKey(): string {
  const fromEnv = process.env.E2E_INTERNAL_API_KEY
  if (fromEnv) return fromEnv
  const envFile = fileURLToPath(new URL('../../backend/.env', import.meta.url))
  const line = existsSync(envFile)
    ? readFileSync(envFile, 'utf8')
        .split(/\r?\n/)
        .find((l) => l.startsWith('INTERNAL_API_KEY='))
    : undefined
  const key = line?.slice('INTERNAL_API_KEY='.length).trim()
  if (!key) {
    throw new Error(
      "INTERNAL_API_KEY yok: backend/.env'e ekleyin ya da E2E_INTERNAL_API_KEY verin.",
    )
  }
  return key
}

export interface CreatedEvent {
  id: number
  code: string
  type: string
  camera_id: number
  camera: { name: string }
}

export type EventKind = 'no_helmet' | 'no_vest' | 'restricted_zone'

/** Testin açtığı olayı tanımak için model adı (detayda "Tespit modeli"). */
export const E2E_MODEL = 'e2e-test'

/** Testlerin açtığı olaylar: `closeCreatedEvents` test sonunda kapatır. */
const createdEventIds: number[] = []

/**
 * Dedektör gibi yeni bir olay açar (201). Her çağrıda yeni `event_id` ve `track_id`.
 * Olay test sonunda `closeCreatedEvents` ile kapatılır; açık listede birikmesin.
 */
export async function createEvent(
  request: APIRequestContext,
  { type = 'no_vest', cameraId = 2 }: { type?: EventKind; cameraId?: number } = {},
): Promise<CreatedEvent> {
  const res = await request.post(`${API}/internal/events`, {
    headers: { 'X-API-Key': internalApiKey() },
    multipart: {
      data: JSON.stringify({
        camera_id: cameraId,
        type,
        confidence: 0.91,
        bbox: [0.2, 0.2, 0.4, 0.7],
        // Aynı kamera + track_id + tür 30 sn içinde bastırılır: her olaya ayrı track.
        track_id: 900_000 + Math.floor(Math.random() * 100_000),
        model_version: E2E_MODEL,
        timestamp: new Date().toISOString(),
        event_id: randomUUID(),
      }),
    },
  })
  expect(res.status(), await res.text()).toBe(201)
  const event: CreatedEvent = await res.json()
  createdEventIds.push(event.id)
  return event
}

/**
 * Testin açtığı olaylardan hâlâ açık (Açık / İnceleniyor) olanları "Kapandı" yapar. Backend'de
 * olay silme ucu yok; kapanan olay açık listeden ve sayaçtan düşer, Kayıtlar'da kalır.
 */
export async function closeCreatedEvents(request: APIRequestContext, token: string) {
  const headers = { Authorization: `Bearer ${token}` }
  while (createdEventIds.length > 0) {
    const id = createdEventIds.pop()!
    const status = await eventStatus(request, token, id)
    if (status !== 'new' && status !== 'reviewing') continue
    await request.patch(`${API}/events/${id}/status`, {
      headers,
      data: { status: 'confirmed', note: 'e2e test sonu' },
    })
  }
}

/** Olayın backend'deki güncel durumu. */
export async function eventStatus(
  request: APIRequestContext,
  token: string,
  id: number,
): Promise<string> {
  const res = await request.get(`${API}/events/${id}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(res.ok()).toBeTruthy()
  return (await res.json()).status
}
