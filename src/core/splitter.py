"""Bölüm ayırma modülü: otomatik başlık, paragraf-korumalı kelime sayısı ve tek parça."""

import re

from core.models import Chapter, SplitMode

# Ortalama doğal Türkçe/İngilizce sesli okuma hızı (1.0x için)
DEFAULT_WORDS_PER_MINUTE = 145

# Başlık algılama deseni (Bölüm 1, 1. Bölüm, Birinci Bölüm, Kısım II, Chapter 4, Part One vb.)
HEADING_PATTERN = re.compile(
    r"^(?:"
    r"(?:bölüm|bolum|kısım|kisim|chapter|part)\s+"
    r"(?:\d{1,3}|[IVXLCDM]{1,8}"
    r"|birinci|ikinci|üçüncü|dördüncü|beşinci|altıncı|yedinci|sekizinci|dokuzuncu|onuncu"
    r"|one|two|three|four|five|six|seven|eight|nine|ten"
    r"|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"(?:\s*[:\-–—.]\s*.*|\s*)$"
    r"|\d{1,3}\s*[.)]\s*(?:bölüm|bolum|kısım|kisim|chapter|part)(?:\s*[:\-–—]?\s*.*)?$"
    r"|(?:birinci|ikinci|üçüncü|dördüncü|beşinci|altıncı|yedinci|sekizinci|dokuzuncu|onuncu"
    r"|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"(?:bölüm|bolum|kısım|kisim|chapter|part)(?:\s*[:\-–—]?\s*.*)?$"
    r")",
    re.IGNORECASE,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")

_TR_ASCII_MAP = str.maketrans(
    {
        "ç": "c",
        "Ç": "c",
        "ğ": "g",
        "Ğ": "g",
        "ı": "i",
        "İ": "i",
        "ö": "o",
        "Ö": "o",
        "ş": "s",
        "Ş": "s",
        "ü": "u",
        "Ü": "u",
    }
)


def count_words(text: str) -> int:
    """Metindeki kelime sayısını döndürür."""
    return len(text.split())


def estimate_duration_seconds(word_count: int, speed: float = 1.0) -> int:
    """Kelime sayısı ve okuma hızına göre tahmini süreyi saniye cinsinden hesaplar."""
    safe_speed = max(0.5, float(speed))
    if word_count <= 0:
        return 0
    return max(1, round((word_count / DEFAULT_WORDS_PER_MINUTE) * 60 / safe_speed))


def format_duration(seconds: int) -> str:
    """Saniyeyi kullanıcı dostu Türkçe süre metnine çevirir."""
    if seconds <= 0:
        return "0 sn"
    minutes, rem_sec = divmod(seconds, 60)
    hours, rem_min = divmod(minutes, 60)
    if hours > 0:
        return f"{hours} sa {rem_min} dk"
    if minutes > 0:
        return f"{minutes} dk {rem_sec:02d} sn"
    return f"{rem_sec} sn"


def slugify_filename(text: str, max_len: int = 42) -> str:
    """Dosya adına uygun, Türkçe karakterlerden arındırılmış güvenli slug üretir."""
    normalized = text.translate(_TR_ASCII_MAP).lower()
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
    if not normalized:
        return "bolum"
    return normalized[:max_len].rstrip("_") or "bolum"


def _is_heading_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 90:
        return False
    # Normal uzun cümleleri başlık sanma
    if stripped.endswith(".") and not re.match(r"^\d{1,3}\.\s*(?:bölüm|bolum|kısım|kisim)", stripped, re.I):
        return False
    return bool(HEADING_PATTERN.match(stripped))


def _build_chapter(index: int, title: str, text: str) -> Chapter:
    cleaned = text.strip()
    words = count_words(cleaned)
    filename = f"{index:02d}_{slugify_filename(title)}.mp3"
    return Chapter(
        index=index,
        title=title.strip() or f"Bölüm {index}",
        text=cleaned,
        word_count=words,
        estimated_seconds=estimate_duration_seconds(words),
        filename=filename,
    )


def _split_oversized_paragraph(paragraph: str, max_words: int) -> list[str]:
    """Tek bir paragraf çok aşırı uzunsa cümle sınırlarından böler."""
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(paragraph) if s.strip()]
    if len(sentences) <= 1:
        return [paragraph]

    chunks: list[str] = []
    current: list[str] = []
    current_words = 0

    for sentence in sentences:
        s_words = count_words(sentence)
        if current and current_words + s_words > max_words:
            chunks.append(" ".join(current))
            current = [sentence]
            current_words = s_words
        else:
            current.append(sentence)
            current_words += s_words

    if current:
        chunks.append(" ".join(current))
    return chunks


def _split_by_word_count(text: str, max_words: int, book_title: str) -> list[Chapter]:
    """Paragraf bütünlüğünü bozmadan hedef kelime sayısına göre bölümler oluşturur."""
    safe_limit = max(100, int(max_words))
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        return []

    raw_units: list[str] = []
    for para in paragraphs:
        if count_words(para) > int(safe_limit * 1.4):
            raw_units.extend(_split_oversized_paragraph(para, safe_limit))
        else:
            raw_units.append(para)

    grouped_texts: list[str] = []
    current_paras: list[str] = []
    current_words = 0

    for unit in raw_units:
        u_words = count_words(unit)
        if current_paras and current_words + u_words > safe_limit:
            grouped_texts.append("\n\n".join(current_paras))
            current_paras = [unit]
            current_words = u_words
        else:
            current_paras.append(unit)
            current_words += u_words

    if current_paras:
        grouped_texts.append("\n\n".join(current_paras))

    base_title = book_title.strip() or "Sesli Kitap"
    if len(grouped_texts) == 1:
        return [_build_chapter(1, base_title, grouped_texts[0])]

    return [
        _build_chapter(idx, f"Bölüm {idx}", chunk)
        for idx, chunk in enumerate(grouped_texts, start=1)
    ]


def _split_by_headings(text: str, max_words: int, book_title: str) -> list[Chapter]:
    """Bölüm / Kısım / Chapter / Part başlıklarını otomatik algılayarak böler."""
    lines = text.split("\n")
    sections: list[tuple[str, list[str]]] = []
    current_title: str | None = None
    current_lines: list[str] = []
    found_headings = 0

    for line in lines:
        if _is_heading_line(line):
            found_headings += 1
            if current_title is not None:
                sections.append((current_title, current_lines))
            elif current_lines:
                preface = "\n".join(current_lines).strip()
                if count_words(preface) > 20:
                    sections.append(("Giriş", current_lines))
            current_title = line.strip()
            current_lines = [line.strip()]
        else:
            current_lines.append(line)

    if current_title is not None:
        sections.append((current_title, current_lines))
    elif current_lines:
        sections.append((book_title.strip() or "Sesli Kitap", current_lines))

    # Yeterli başlık algılanamazsa kelime sayısına veya tek parçaya güvenli geçiş
    if found_headings == 0 or len(sections) < 2:
        if count_words(text) > max_words:
            return _split_by_word_count(text, max_words, book_title)
        return [_build_chapter(1, book_title.strip() or "Sesli Kitap", text)]

    chapters: list[Chapter] = []
    for title, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        body = re.sub(r"\n{3,}", "\n\n", body)
        if not body:
            continue
        chapters.append(_build_chapter(len(chapters) + 1, title, body))

    if not chapters:
        return [_build_chapter(1, book_title.strip() or "Sesli Kitap", text)]
    return chapters


def split_into_chapters(
    text: str,
    mode: SplitMode,
    max_words: int = 1500,
    book_title: str = "sesli_kitap",
) -> list[Chapter]:
    """Seçilen moda göre metni bölümlere ayırır."""
    cleaned = text.strip()
    if not cleaned:
        return []

    if mode == SplitMode.SINGLE:
        return [_build_chapter(1, book_title.strip() or "Sesli Kitap", cleaned)]
    if mode == SplitMode.WORD_COUNT:
        return _split_by_word_count(cleaned, max_words=max_words, book_title=book_title)
    return _split_by_headings(cleaned, max_words=max_words, book_title=book_title)
