import type { Camera, CameraCreate, CameraUpdate, Paginated } from '@/types'
import { apiBaseUrl, apiRequest, withToken } from './client'

/**
 * Liste uçları sayfalı zarf döner. Kamera sayısı az: tek istekte en çok 200 (backend üst sınırı).
 * `useCameras` yalnızca `.items`'ı önbelleğe alır.
 */
export function getCameras(signal?: AbortSignal) {
  return apiRequest<Paginated<Camera>>('/cameras', { query: { limit: 200 }, signal })
}

/** Yalnızca admin. */
export function createCamera(camera: CameraCreate) {
  return apiRequest<Camera>('/cameras', { method: 'POST', json: camera })
}

/** Yalnızca admin. Gönderilmeyen alanlar değişmez (aktif / pasif için `{ is_active }`). */
export function updateCamera(id: number, update: CameraUpdate) {
  return apiRequest<Camera>(`/cameras/${id}`, { method: 'PATCH', json: update })
}

/**
 * Kamera kartındaki görüntünün adresi: `GET /cameras/{id}/stream` (MJPEG). `<img src>` olarak
 * kullanılır. `<img>` Authorization başlığı gönderemez; token `?token=` ile gider (`withToken`).
 * Hata kodunu (`401`, `404`, `503`) `<img>` göremez, yalnızca `onError` gelir.
 * Mock modda aynı adresi MSW yakalar ve `public/assets/cam-N.png` karesini döner.
 */
export function cameraFrameUrl(id: number): string {
  return withToken(`${apiBaseUrl()}/cameras/${id}/stream`)
}
