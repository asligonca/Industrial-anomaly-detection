"""İSG mevzuat metinlerini `regulations/` klasöründen okur.

Metinler ilk aşamada doğrudan prompt'a girer (pgvector'a geçilirse yerini `search_regulations`
alır). Her olay türü için hangi dosyaların okunacağı `TYPE_FILES`'ta durur; dosya yoksa atlanır.
"""

from functools import cache
from pathlib import Path

REGULATIONS_DIR = Path(__file__).parent / "regulations"

# Prompt'u şişirmemek için bir olayda en fazla bu kadar karakter mevzuat gider
MAX_CHARS = 12000

TYPE_FILES: dict[str, list[str]] = {
    "no_helmet": ["genel.md", "kkd.md"],
    "no_vest": ["genel.md", "kkd.md"],
    "restricted_zone": ["genel.md", "yasakli_bolge.md"],
}


@cache
def load(event_type: str) -> str:
    """Olay türüne ait mevzuat metni; ilgili dosya yoksa boş metin."""
    chunks: list[str] = []
    for name in TYPE_FILES.get(event_type, []):
        path = REGULATIONS_DIR / name
        if path.is_file():
            chunks.append(path.read_text(encoding="utf-8").strip())
    return "\n\n".join(chunks)[:MAX_CHARS]


# Operatör mevzuat sorusu sorduğunda tüm özetler prompt'a girer (yalnızca bu durumda, token için)
QUESTION_WORDS = (
    "mevzuat",
    "yönetmeli",
    "kanun",
    "madde",
    "6331",
    "ceza",
    "yasal",
    "yasası",
    "yasaya",
    "yasada",
    "hüküm",
    "kkd",
    "aykırı",
    "zorunlu",
    "yükümlü",
    "isg",
    "iş sağlığı",
    "koruyucu donanım",
)
ALL_FILES = ["genel.md", "kkd.md", "yasakli_bolge.md"]


def _fold(text: str) -> str:
    """Küçük harfe çevirir; `İ`/`I`/`ı` farkını siler (`İSG`, `ISG`, `isg` aynı olur).

    `İ`, `casefold` ile `i` + birleşik nokta olduğu için önce elle çevrilir.
    """
    return text.replace("İ", "i").replace("I", "ı").casefold().replace("ı", "i")


def is_question(query: str) -> bool:
    """Soru mevzuatla ilgili görünüyor mu (anahtar kelime kontrolü).

    Kelimeler kök olarak yazılır: Türkçe ek ve ünsüz yumuşaması alt dizeyi bozmasın
    (`yönetmelik` → `yönetmeliğe`).
    """
    text = _fold(query)
    return any(_fold(word) in text for word in QUESTION_WORDS)


@cache
def load_all() -> str:
    """Tüm mevzuat özetleri; mevzuat sorularında asistan prompt'una eklenir."""
    chunks = []
    for name in ALL_FILES:
        path = REGULATIONS_DIR / name
        if path.is_file():
            chunks.append(path.read_text(encoding="utf-8").strip())
    return "\n\n".join(chunks)[: MAX_CHARS * 2]
