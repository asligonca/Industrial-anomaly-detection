import type { Camera } from '@/types'

/**
 * Kameranın bağlantı durumu (`GET /cameras` -> `online`):
 * - `inactive`: kamera pasif (`is_active: false`)
 * - `offline`: dedektör kamerayı çevrimdışı bildiriyor (`online: false`)
 * - `unknown`: dedektöre ulaşılamıyor (`online: null`) ya da alan yok; çevrimdışı sayılmaz
 * - `online`: dedektör çevrimiçi bildiriyor
 */
export type CameraConnection = 'inactive' | 'offline' | 'unknown' | 'online'

export function cameraConnection(camera: Pick<Camera, 'is_active' | 'online'>): CameraConnection {
  if (!camera.is_active) return 'inactive'
  if (camera.online === true) return 'online'
  if (camera.online === false) return 'offline'
  return 'unknown'
}
