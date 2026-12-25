"""Veri modelleri ve gelecek sürüm (oynatıcı, sayfa aralığı) şemaları."""

from dataclasses import dataclass
from enum import Enum


class SplitMode(str, Enum):
    """Bölüm ayırma stratejileri."""

    AUTO_HEADING = "auto_heading"
    WORD_COUNT = "word_count"
    SINGLE = "single"


@dataclass(frozen=True)
class VoiceOption:
    """Desteklenen Edge Neural ses seçeneği."""

    id: str
    label: str
    language: str
    gender: str


@dataclass(frozen=True)
class PageRange:
    """Gelecek sürümde PDF/e-kitap sayfa aralığı seçimi için hazır model."""

    start_page: int = 1
    end_page: int | None = None


@dataclass
class Chapter:
    """Seslendirilmeye hazır veya seslendirilmiş tek bir bölüm."""

    index: int
    title: str
    text: str
    word_count: int
    estimated_seconds: int
    filename: str
    audio_bytes: bytes | None = None
    file_path: str | None = None


@dataclass
class ConversionProgress:
    """Arayüze bildirilen dönüştürme ilerleme bilgisi."""

    current_chapter: int
    total_chapters: int
    overall_ratio: float
    message: str


@dataclass
class PlaybackBookmark:
    """Gelecek sürümde kaldığı yeri hatırlayan oynatıcı ve uyku zamanlayıcısı modeli."""

    book_id: str
    chapter_index: int
    position_ms: int
