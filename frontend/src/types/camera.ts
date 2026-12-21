/** Kamerada çalışan KKD kontrolü (dedektör PR #56). */
export type CameraCheck = 'helmet' | 'vest'

/** `cameras` tablosunun Read şeması. */
export interface Camera {
  id: number
  /** Backend id'den üretir: 3 -> "KAM-03" (olay koduyla aynı mantık). */
  code: string
  name: string
  /** Boş bırakılabilir: `null`. */
  location: string | null
  /**
   * RTSP adresi ya da video dosyası yolu; backend'de boş olabilir (`null`). Parola backend'de
   * maskelenir: "rtsp://kullanici:***@10.0.1.11/stream" (gerçek parola API'den hiç dönmez).
   */
  stream_url: string | null
  is_active: boolean
  /** Ekrandaki kamera grubu (Üretim, Depo...). SQL'de `GROUP` ayrılmış kelime olduğu için `area`. */
  area: string
  created_at: string
  /**
   * Dedektöre göre bağlantı durumu, yalnızca `GET /cameras` listesinde (POST / PATCH yanıtında
   * yok). `true` çevrimiçi; `false` çevrimdışı, dedektörde çalışmıyor ya da kamera pasif; `null`
   * dedektöre ulaşılamıyor (durum bilinmiyor, çevrimdışı gösterilmez). Backend ~5 sn önbellekler.
   * Okumak için `lib/cameraConnection`.
   */
  online?: boolean | null
  /**
   * Dedektörün bu kamerada çalıştırdığı kontroller; en az biri, varsayılan `["helmet"]`.
   * Backend alanı henüz göndermiyor (Berkay'ın PR'ı bekleniyor): alan yoksa arayüz kontrolleri
   * göstermez. Adı ve biçimi o PR'la kesinleşir.
   */
  checks?: CameraCheck[]
}

/** `POST /cameras` gövdesi. `location` boş, `is_active` verilmezse `true`. */
export interface CameraCreate {
  name: string
  area: string
  stream_url: string
  location?: string
  is_active?: boolean
  /** Boş olamaz; verilmezse `["helmet"]`. */
  checks?: CameraCheck[]
}

/** `PATCH /cameras/{id}`: gönderilmeyen alan değişmez (`stream_url` dahil). */
export type CameraUpdate = Partial<CameraCreate>
