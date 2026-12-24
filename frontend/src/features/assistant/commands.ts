import type { NavItem } from '@/components/layout/navItems'

/** Asistanın backend'e sormadan, ön yüzde uyguladığı komut. */
export type AssistantCommand =
  | { type: 'open_page'; to: NavItem['to'] }
  | { type: 'open_camera'; cameraId: number }
  | { type: 'claim_latest_event' }

/** Cümlenin anlamını değiştirmeyen sözcükler; eşleştirmeden önce atılır. */
const FILLERS = new Set(['lütfen', 'bana', 'şimdi', 'hadi', 'geri', 'tekrar'])

/** Emir ya da rica: "aç", "açar mısın", "açabilir misin". Olumsuzlar ("açma") eşleşmez. */
const OPEN_VERB =
  '(?:aç|göster|git|gir|geç|dön|getir|götür' +
  '|(?:açar|gösterir|gider|girer|geçer|döner|getirir|götürür) m[ıiuü]s[ıiuü]n' +
  '|(?:aça|göstere|gide|gire|geçe|döne|getire|götüre)bilir misin)'

/** Sayfa adları, ek almış halleriyle ("olaylara", "kayıtları"). Adresler `navItems` ile aynı. */
const PAGE_NAMES: [to: NavItem['to'], name: string][] = [
  [
    '/',
    'canlı\\p{L}*(?: (?:izleme|görüntü|yayın)\\p{L}*)?|ana (?:sayfa|ekran)\\p{L}*|anasayfa\\p{L}*',
  ],
  ['/events', 'olaylar\\p{L}*'],
  ['/records', 'kayıtlar\\p{L}*'],
  ['/agents', 'ajan akış\\p{L}*|ajanlar\\p{L}*'],
  ['/admin/cameras', 'kameralar\\p{L}* (?:ve )?bölgeler\\p{L}*'],
  ['/admin/users', 'kullanıcılar\\p{L}*'],
  ['/admin/audit', 'denetim kayıtlar\\p{L}*'],
]

const pagePatterns = PAGE_NAMES.map(([to, name]) => ({
  to,
  pattern: new RegExp(`^(?:${name})(?: (?:sayfa|ekran|bölüm)\\p{L}*)? ${OPEN_VERB}$`, 'u'),
}))

/** Kameranın kendisi, görüntüsü ya da (tekil) olayı: "KAM-02'nin görüntüsünü aç". */
const CAMERA_TARGET = '(?: (?:kamera\\p{L}*|görüntü\\p{L}*|içine|olay(?:ı|ını|ına)))?'

/**
 * "kam 2 yi aç", "kamera 2 nin görüntüsünü göster". Ses tanıma "KAM" kodunu "cam" / "kan" diye de
 * yazabiliyor; ardından numara geldiği için karışmaz.
 */
const cameraThenNumber = new RegExp(
  `^(?:kam|cam|kan|kamera) (\\d{1,4})(?: [yn]?[ıiuüea]n?)?${CAMERA_TARGET} ${OPEN_VERB}$`,
  'u',
)

/** "2 kamerayı aç" ("2." ve "ikinci" de böyle gelir), "2 numaralı kamerayı göster". */
const numberThenCamera = new RegExp(
  `^(\\d{1,4})(?: (?:numaralı|nolu|no lu|[ıiuü]?nc[ıiuü]))? kamera\\p{L}*${CAMERA_TARGET} ${OPEN_VERB}$`,
  'u',
)

const claimLatest = new RegExp(
  '^(?:en son|son|en yeni) (?:açık |yeni )?(?:olayı|alarmı|ihlali) ' +
    '(?:üstlen|üstleniyorum|üstlenmek istiyorum|üstlenir misin|incelemeye al|üzerime al)$',
  'u',
)

const NUMBER_WORDS: Record<string, number> = {
  sıfır: 0,
  bir: 1,
  iki: 2,
  üç: 3,
  dört: 4,
  dörd: 4,
  beş: 5,
  altı: 6,
  yedi: 7,
  sekiz: 8,
  dokuz: 9,
  on: 10,
}

/** Sayı sözcüğü ve eki: "iki", "ikiyi", "ikinin", "ikinci". */
const numberWord = new RegExp(
  `^(${Object.keys(NUMBER_WORDS).join('|')})(?:[yn]?[ıiuüea]n?|[ıiuü]?nc[ıiuü]\\p{L}*)?$`,
  'u',
)

/** Sayı sözcüklerini rakama çevirir: "sıfır ikiyi" -> "2", "on ikinci" -> "12". */
function digitizeNumbers(text: string): string {
  return text
    .split(' ')
    .map((word) => {
      const stem = numberWord.exec(word)?.[1]
      return stem === undefined ? word : String(NUMBER_WORDS[stem])
    })
    .join(' ')
    .replace(/(^| )10 ([1-9])(?= |$)/, (_, before, unit) => `${before}1${unit}`)
    .replace(/(^| )(?:0 )+(?=\d)/, '$1')
}

/** Küçük harf (Türkçe), noktalama yerine boşluk, harfle rakam ayrı: "KAM-02'yi" -> "kam 02 yi". */
function normalize(text: string): string {
  return text
    .normalize('NFC')
    .toLocaleLowerCase('tr-TR')
    .replace(/[^\p{L}\d]+/gu, ' ')
    .replace(/(\p{L})(?=\d)|(\d)(?=\p{L})/gu, '$& ')
    .split(' ')
    .filter((word) => word && !FILLERS.has(word))
    .join(' ')
}

/**
 * Söylenen ya da yazılan metin bir komutsa onu, değilse `null` döner (soru backend'e gider).
 * Cümlenin tamamı kalıba uymalı: "Kayıtlarda kaç ihlal var?" sayfa açmaz, soru olarak kalır.
 */
export function parseAssistantCommand(raw: string): AssistantCommand | null {
  const text = normalize(raw)

  const page = pagePatterns.find(({ pattern }) => pattern.test(text))
  if (page) return { type: 'open_page', to: page.to }

  if (claimLatest.test(text)) return { type: 'claim_latest_event' }

  // Ses tanıma "kamera ikiyi aç"ı "kamera ihtiyaç" diye yazabiliyor.
  const withDigits = digitizeNumbers(text.replace(/^(kam|kamera) ihtiyaç$/, '$1 2 aç'))
  const camera = cameraThenNumber.exec(withDigits) ?? numberThenCamera.exec(withDigits)
  if (camera) return { type: 'open_camera', cameraId: Number(camera[1]) }

  return null
}
