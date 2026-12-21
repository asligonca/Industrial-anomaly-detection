import { cameraCode } from '@/lib/labels'
import type { Camera } from '@/types'
import { atDay } from './time'

/** Kontroller dedektör demosuyla aynı: yelek KAM-02 ve KAM-03'te açık (KAM-01'de model zayıf). */
export const cameras: Camera[] = [
  {
    id: 1,
    code: cameraCode(1),
    name: 'Üretim Hattı A',
    location: 'Tesis 2 · Üretim',
    stream_url: 'rtsp://10.0.1.11/stream',
    is_active: true,
    area: 'Üretim',
    checks: ['helmet'],
    created_at: atDay(120, '10:00:00'),
  },
  {
    id: 2,
    code: cameraCode(2),
    name: 'Depo Rafları',
    location: 'Tesis 2 · Depo',
    stream_url: 'rtsp://10.0.1.12/stream',
    is_active: true,
    area: 'Depo',
    checks: ['helmet', 'vest'],
    created_at: atDay(120, '10:00:00'),
  },
  {
    id: 3,
    code: cameraCode(3),
    name: 'Kimyasal Depo',
    location: 'Tesis 2 · Kimyasal alan',
    stream_url: 'rtsp://10.0.1.13/stream',
    is_active: true,
    area: 'Kısıtlı bölgeler',
    checks: ['helmet', 'vest'],
    created_at: atDay(120, '10:00:00'),
  },
  {
    id: 4,
    code: cameraCode(4),
    name: 'Yükleme Rampası',
    location: 'Tesis 2 · Sevkiyat',
    stream_url: 'rtsp://10.0.1.14/stream',
    is_active: true,
    area: 'Depo',
    checks: ['helmet'],
    created_at: atDay(120, '10:00:00'),
  },
  {
    id: 5,
    code: cameraCode(5),
    name: 'Kaynak Atölyesi',
    location: 'Tesis 1 · Atölye',
    stream_url: 'rtsp://10.0.1.15/stream',
    // Pasif durumunu test etmek için kapalı (çevrimdışı: KAM-04, `mocks/db.ts`).
    is_active: false,
    area: 'Üretim',
    checks: ['helmet'],
    created_at: atDay(120, '10:00:00'),
  },
  {
    id: 6,
    code: cameraCode(6),
    name: 'Ana Giriş',
    location: 'Tesis 1 · Giriş',
    stream_url: 'rtsp://admin:giris2026@10.0.1.16/stream',
    is_active: true,
    area: 'Kısıtlı bölgeler',
    checks: ['helmet'],
    created_at: atDay(120, '10:00:00'),
  },
]
