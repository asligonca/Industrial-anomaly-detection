/**
 * "Hey SENTRA" ve ses tanımanın onu yazabildiği haller: "hey sentıra", "hay santra", "hey
 * central", "hey santral", "hey sen tra". "Hey" şart: konuşmada tek başına geçen "santral"
 * asistanı uyandırmasın.
 */
const WAKE_WORD =
  /(?<!\p{L})(?:hey|hay|hei|ey)[\s,]*(?:[sc][ea]n ?t[ıiue]?r[ao]l?|[sc]enter)(?!\p{L})[\s,.!?:]*/iu

/**
 * Metinde uyandırma sözü varsa ondan sonra söyleneni döner ("Hey SENTRA, kayıtları göster" ->
 * "kayıtları göster"; yalnızca söz söylendiyse boş metin). Yoksa `null`.
 */
export function textAfterWakeWord(text: string): string | null {
  const match = WAKE_WORD.exec(text)
  return match ? text.slice(match.index + match[0].length).trim() : null
}
