/**
 * API kodu -> ekran etiketi. API'ye her zaman kod gider, ekrana her zaman etiket çıkar.
 * Backend kodları değiştirirse yalnızca bu dosya ve `src/types` güncellenir.
 */
import type {
  AgentName,
  CameraCheck,
  EventStatus,
  EventType,
  Role,
  RuleType,
  Severity,
} from '@/types'

export const eventTypeLabels: Record<EventType, string> = {
  restricted_zone: 'Yasak bölge',
  no_helmet: 'Baret yok',
  no_vest: 'Yelek yok',
  unregistered_visitor: 'Kayıtsız ziyaretçi',
  forklift_proximity: 'Forklift–yaya yakınlığı',
  no_face_shield: 'Yüz siperi yok',
  smoke_detected: 'Duman algılandı',
  person_near_equipment: 'Ekipman yanında insan',
}

/** İstatistik grafiğinde tür adları daha geniş gruplar halinde gösterilir. */
export const eventTypeStatLabels: Record<EventType, string> = {
  ...eventTypeLabels,
  no_helmet: 'Baret / KKD eksikliği',
  no_vest: 'Yelek eksikliği',
  unregistered_visitor: 'Ziyaretçi',
}

export const severityLabels: Record<Severity, string> = {
  critical: 'KRİTİK',
  high: 'YÜKSEK',
  medium: 'ORTA',
  info: 'BİLGİ',
}

export const eventStatusLabels: Record<EventStatus, string> = {
  new: 'Açık',
  reviewing: 'İnceleniyor',
  confirmed: 'Kapandı',
  false_alarm: 'Yanlış alarm',
}

export const ruleTypeLabels: Record<RuleType, string> = {
  restricted: 'Yasak bölge',
  ppe_helmet_vest: 'Baret ve yelek',
  ppe_helmet: 'Baret',
  ppe_vest: 'Yelek',
  forklift_proximity: 'Forklift–yaya yakınlığı',
  smoke_fire: 'Duman / yangın',
  person_near_equipment: 'Ekipman yanında insan',
}

/**
 * Tür etiketi. Backend bilmediğimiz bir kod gönderirse (yeni tür eklendiyse) arayüz çökmez, kodu
 * olduğu gibi yazar. Ekranlar haritayı doğrudan değil bunu kullanır.
 */
export function eventTypeLabel(type: EventType): string {
  return (eventTypeLabels as Partial<Record<string, string>>)[type] ?? type
}

/** İstatistik grafiğindeki geniş tür adı; bilinmeyen kodda kodun kendisi. */
export function eventTypeStatLabel(type: EventType): string {
  return (eventTypeStatLabels as Partial<Record<string, string>>)[type] ?? type
}

/** Geçerli kodlar, etiket haritalarından türetilir; yeni kod eklenince tek yerde tutulur. */
export const eventTypes = Object.keys(eventTypeLabels) as EventType[]
export const eventStatuses = Object.keys(eventStatusLabels) as EventStatus[]
export const severities = Object.keys(severityLabels) as Severity[]
export const ruleTypes = Object.keys(ruleTypeLabels) as RuleType[]

export const agentLabels: Record<AgentName, string> = {
  watcher: 'Gözcü Ajan',
  regulation: 'İSG Mevzuat Ajanı',
  coordinator: 'Koordinatör Ajan',
}

export const roleLabels: Record<Role, string> = {
  admin: 'Yönetici',
  operator: 'Operatör',
}

export const roles = Object.keys(roleLabels) as Role[]

/** Olaylar ekranındaki filtre kategorisi. Saklanmaz, `type`'tan türetilir. */
export type EventCategory = 'helmet' | 'vest' | 'restricted' | 'other'

export const eventCategoryLabels: Record<EventCategory, string> = {
  helmet: 'Baret',
  vest: 'Yelek',
  restricted: 'Yasak bölge',
  other: 'Diğer',
}

export function eventCategory(type: EventType): EventCategory {
  if (type === 'no_helmet') return 'helmet'
  if (type === 'no_vest') return 'vest'
  if (type === 'restricted_zone') return 'restricted'
  return 'other'
}

export const eventCategories = Object.keys(eventCategoryLabels) as EventCategory[]

const normalizeText = (text: string) => text.toLocaleLowerCase('tr-TR')

/**
 * Arama metniyle eşleşen türler: Türkçe adın (ya da istatistik adının) bir kelimesi metinle
 * başlıyorsa ("bar" -> Baret yok). Backend Türkçe adları bilmez; arayüz bunları `type`
 * parametresine çevirir. Kelime başı aranır ki "an" gibi kısa metin her türü yakalamasın.
 */
export function eventTypesMatching(text: string): EventType[] {
  const query = normalizeText(text.trim())
  if (!query) return []
  return eventTypes.filter((type) =>
    [eventTypeLabels[type], eventTypeStatLabels[type]].some((label) =>
      normalizeText(label)
        .split(/[\s/–-]+/)
        .some((word) => word.startsWith(query)),
    ),
  )
}

/** Kategorinin kapsadığı türler. API'ye `?type=` olarak bunlar gider. */
export function eventCategoryTypes(category: EventCategory): EventType[] {
  return eventTypes.filter((type) => eventCategory(type) === category)
}

/** 14 -> "OLY-014" */
export function eventCode(id: number): string {
  return `OLY-${String(id).padStart(3, '0')}`
}

export const cameraCheckLabels: Record<CameraCheck, string> = {
  helmet: 'Baret',
  vest: 'Yelek',
}

/** Ekrandaki sırayla: önce baret, sonra yelek. */
export const cameraChecks = Object.keys(cameraCheckLabels) as CameraCheck[]

/** Varsayılan kontroller: yalnızca baret (backend ve dedektörle aynı). */
export const DEFAULT_CAMERA_CHECKS: CameraCheck[] = ['helmet']

/** ["helmet", "vest"] -> "Baret + Yelek". Sıra gelen diziden bağımsız. */
export function cameraChecksLabel(checks: readonly CameraCheck[]): string {
  return cameraChecks
    .filter((check) => checks.includes(check))
    .map((check) => cameraCheckLabels[check])
    .join(' + ')
}

/** 6 -> "KAM-06" */
export function cameraCode(id: number): string {
  return `KAM-${String(id).padStart(2, '0')}`
}
