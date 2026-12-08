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
QUESTION_WORDS = ("mevzuat", "yönetmelik", "kanun", "madde", "6331", "ceza", "yasa", "hüküm", "kkd")
ALL_FILES = ["genel.md", "kkd.md", "yasakli_bolge.md"]


def is_question(query: str) -> bool:
    """Soru mevzuatla ilgili görünüyor mu (anahtar kelime kontrolü)."""
    text = query.casefold().replace("İ", "i").replace("I", "ı")
    return any(word in text for word in QUESTION_WORDS)


@cache
def load_all() -> str:
    """Tüm mevzuat özetleri; mevzuat sorularında asistan prompt'una eklenir."""
    chunks = []
    for name in ALL_FILES:
        path = REGULATIONS_DIR / name
        if path.is_file():
            chunks.append(path.read_text(encoding="utf-8").strip())
    return "\n\n".join(chunks)[: MAX_CHARS * 2]
