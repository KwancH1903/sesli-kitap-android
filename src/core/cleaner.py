"""Türkçe ve İngilizce metinleri doğal seslendirmeye hazırlayan temizleyici modül."""

import re

# Kontrol karakterleri (tab ve newline korunur)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\u200c\u200d\ufeff]")

# Tek başına duran sayfa numaraları (örn: 42, - 12 -, [12], Sayfa 8 / 120)
_STANDALONE_PAGE_NUM_RE = re.compile(
    r"^\s*(?:"
    r"[-–—]?\s*\d{1,4}\s*[-–—]?"
    r"|\[\s*\d{1,4}\s*\]"
    r"|(?:sayfa|page)\s+\d{1,4}(?:\s*/\s*\d{1,4})?"
    r")\s*$",
    re.IGNORECASE | re.MULTILINE,
)

# Satır sonunda tireyle bölünen kelimeler (küçük harfli devam)
_HYPHEN_LOWER_RE = re.compile(
    r"([A-Za-zÇĞİÖŞÜçğıöşü]{2,})[-\u00ad][ \t]*\n[ \t]*([a-zçğıöşü]{2,})"
)

# Satır sonunda tireyle bölünen BÜYÜK HARFLİ kelimeler (örn: TÜRK-\nÇE)
_HYPHEN_UPPER_RE = re.compile(
    r"([A-ZÇĞİÖŞÜ]{2,})[-\u00ad][ \t]*\n[ \t]*([A-ZÇĞİÖŞÜ]{2,})"
)

# Çoklu yatay boşluklar
_MULTI_SPACE_RE = re.compile(r"[ \t]+")

# Paragraf içindeki yumuşak satır sonlarını ayıklamak için başlık ön kontrolü
_HEADING_HINT_RE = re.compile(
    r"^(?:"
    r"(?:bölüm|bolum|kısım|kisim|chapter|part)\b"
    r"|\d{1,3}\s*[.)]\s*(?:bölüm|bolum|kısım|kisim|chapter|part)\b"
    r"|(?:birinci|ikinci|üçüncü|dördüncü|beşinci|altıncı|yedinci|sekizinci|dokuzuncu|onuncu"
    r"|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"(?:bölüm|bolum|kısım|kisim|chapter|part)\b"
    r")",
    re.IGNORECASE,
)

_BULLET_LINE_RE = re.compile(r"^(?:[-*•▪◦]|\d{1,3}[.)])\s+")
_SENTENCE_END_CHARS = (".", "!", "?", "…", ":", ";", '"', "”", "’", "'")


def _join_soft_wrapped_paragraph(block: str) -> str:
    """PDF gibi satır sonundan kırılmış paragraf içi satırları doğal akışta birleştirir."""
    raw_lines = [line.strip() for line in block.split("\n") if line.strip()]
    if len(raw_lines) <= 1:
        return raw_lines[0] if raw_lines else ""

    merged: list[str] = []
    for line in raw_lines:
        is_heading = bool(_HEADING_HINT_RE.match(line)) and len(line) <= 95
        is_bullet = bool(_BULLET_LINE_RE.match(line))

        if not merged:
            merged.append(line)
            continue

        prev = merged[-1]
        prev_is_heading = bool(_HEADING_HINT_RE.match(prev)) and len(prev) <= 95

        if is_heading or prev_is_heading or is_bullet:
            merged.append(line)
            continue

        if prev.endswith(_SENTENCE_END_CHARS) and len(prev) < 60:
            merged.append(line)
            continue

        # Normal yumuşak satır kaydırmasını boşlukla birleştir
        merged[-1] = f"{prev} {line}"

    return "\n".join(merged)


def clean_text(raw_text: str) -> str:
    """Ham belge metnini sesli okuma için akıllıca temizler.

    Yapılan işlemler:
    1. Satır sonlarını normalize eder ve görünmez kontrol karakterlerini kaldırır.
    2. Tek başına duran sayfa numaralarını siler.
    3. Satır sonlarında tireyle bölünen kelimeleri birleştirir.
    4. Gereksiz boşlukları temizler ve paragraf bütünlüğünü korur.
    """
    if not raw_text:
        return ""

    # 1. Satır sonu ve görünmez karakter normalizasyonu
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")
    text = _CONTROL_CHARS_RE.sub("", text)

    # 2. Tek başına duran sayfa numaralarını kaldır
    text = _STANDALONE_PAGE_NUM_RE.sub("", text)

    # 3. Satır sonunda tireyle bölünen kelimeleri birleştir
    text = _HYPHEN_LOWER_RE.sub(r"\1\2", text)
    text = _HYPHEN_UPPER_RE.sub(r"\1\2", text)

    # 4. Her satırdaki yatay boşlukları sadeleştir
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)

    # 3 veya daha fazla ardışık boş satırı paragraf ayıracına indir
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    # 5. Paragraf içi yumuşak satır sonlarını akıcı TTS cümlelerine dönüştür
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    cleaned_blocks: list[str] = []
    for block in blocks:
        joined = _join_soft_wrapped_paragraph(block)
        if joined:
            cleaned_blocks.append(joined)

    return "\n\n".join(cleaned_blocks).strip()
