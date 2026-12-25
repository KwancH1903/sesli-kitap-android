"""Ücretsiz Microsoft Neural (edge-tts) seslendirme ve ZIP paketleme motoru."""

import asyncio
from collections.abc import Callable
import io
import re
import zipfile

import edge_tts

from core.models import Chapter, VoiceOption

VOICE_OPTIONS: tuple[VoiceOption, ...] = (
    VoiceOption(
        id="tr-TR-EmelNeural",
        label="Türkçe Kadın — Emel (Doğal)",
        language="tr-TR",
        gender="Kadın",
    ),
    VoiceOption(
        id="tr-TR-AhmetNeural",
        label="Türkçe Erkek — Ahmet (Doğal)",
        language="tr-TR",
        gender="Erkek",
    ),
    VoiceOption(
        id="en-US-AriaNeural",
        label="English (US) Female — Aria",
        language="en-US",
        gender="Female",
    ),
    VoiceOption(
        id="en-US-GuyNeural",
        label="English (US) Male — Guy",
        language="en-US",
        gender="Male",
    ),
    VoiceOption(
        id="en-GB-SoniaNeural",
        label="English (UK) Female — Sonia",
        language="en-GB",
        gender="Female",
    ),
    VoiceOption(
        id="en-GB-RyanNeural",
        label="English (UK) Male — Ryan",
        language="en-GB",
        gender="Male",
    ),
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


def speed_to_rate_str(speed: float) -> str:
    """0.75x - 1.50x arasındaki hız çarpanını edge-tts rate formatına ('-25%', '+50%') çevirir."""
    clamped = max(0.75, min(1.50, float(speed)))
    pct = round((clamped - 1.0) * 100)
    return f"{pct:+d}%"


def _split_long_sentence(sentence: str, max_chars: int) -> list[str]:
    """Çok uzun tek bir cümleyi kelime sınırından parçalara ayırır."""
    words = sentence.split()
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for word in words:
        addition = len(word) + (1 if current else 0)
        if current and current_len + addition > max_chars:
            chunks.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len += addition

    if current:
        chunks.append(" ".join(current))
    return chunks


def split_text_for_tts(text: str, max_chars: int = 2800) -> list[str]:
    """Uzun bölümleri mobil ağda kopmayacak yaklaşık 2800 karakterlik parçalara ayırır."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", cleaned) if p.strip()]
    units: list[str] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            units.append(para)
        else:
            sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(para) if s.strip()]
            for sentence in sentences:
                if len(sentence) <= max_chars:
                    units.append(sentence)
                else:
                    units.extend(_split_long_sentence(sentence, max_chars))

    chunks: list[str] = []
    current_parts: list[str] = []
    current_len = 0

    for unit in units:
        sep_len = 2 if current_parts else 0
        if current_parts and current_len + sep_len + len(unit) > max_chars:
            chunks.append("\n\n".join(current_parts))
            current_parts = [unit]
            current_len = len(unit)
        else:
            current_parts.append(unit)
            current_len += sep_len + len(unit)

    if current_parts:
        chunks.append("\n\n".join(current_parts))
    return chunks


def extract_preview_snippet(text: str, max_words: int = 75) -> str:
    """İlk bölümden hızlı ses önizlemesi için cümle sonuna dikkat ederek kısa bir kesit alır."""
    words = text.split()
    if len(words) <= max_words:
        return text.strip()

    snippet = " ".join(words[:max_words])
    last_punct = max(snippet.rfind("."), snippet.rfind("!"), snippet.rfind("?"))
    if last_punct > len(snippet) // 2:
        return snippet[: last_punct + 1].strip()
    return snippet.strip() + "..."


class EdgeTTSEngine:
    """Yeniden deneme ve iptal destekli edge-tts seslendirme sınıfı."""

    def __init__(self, max_retries: int = 3, chunk_max_chars: int = 2800) -> None:
        self.max_retries = max_retries
        self.chunk_max_chars = chunk_max_chars

    async def _stream_chunk(self, text: str, voice_id: str, rate: str) -> bytes:
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            buffer = bytearray()
            try:
                communicate = edge_tts.Communicate(
                    text=text,
                    voice=voice_id,
                    rate=rate,
                )
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio":
                        data = chunk.get("data")
                        if data:
                            buffer.extend(data)
                if not buffer:
                    raise RuntimeError("TTS servisi boş ses verisi döndürdü.")
                return bytes(buffer)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(1.2 * attempt)
        raise RuntimeError(
            f"Seslendirme sırasında ağ/servis hatası oluştu: {last_error}"
        ) from last_error

    async def synthesize_preview(
        self,
        text: str,
        voice_id: str,
        speed: float = 1.0,
        max_words: int = 75,
    ) -> bytes:
        """İlk bölümden hızlı önizleme MP3 verisi üretir."""
        snippet = extract_preview_snippet(text, max_words=max_words)
        if not snippet:
            raise ValueError("Önizleme için yeterli metin bulunamadı.")
        rate = speed_to_rate_str(speed)
        return await self._stream_chunk(snippet, voice_id=voice_id, rate=rate)

    async def synthesize_chapter(
        self,
        chapter: Chapter,
        voice_id: str,
        speed: float = 1.0,
        cancel_event: asyncio.Event | None = None,
        on_chunk_progress: Callable[[int, int], None] | None = None,
    ) -> bytes:
        """Tek bir bölümü parçalı olarak seslendirip birleştirilmiş MP3 baytlarını döndürür."""
        chunks = split_text_for_tts(chapter.text, max_chars=self.chunk_max_chars)
        if not chunks:
            raise ValueError(f"'{chapter.title}' bölümünde seslendirilecek metin yok.")

        rate = speed_to_rate_str(speed)
        combined = bytearray()
        total = len(chunks)

        for idx, chunk_text in enumerate(chunks, start=1):
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError("İşlem kullanıcı tarafından durduruldu.")

            audio_part = await self._stream_chunk(
                chunk_text,
                voice_id=voice_id,
                rate=rate,
            )
            combined.extend(audio_part)

            if on_chunk_progress is not None:
                on_chunk_progress(idx, total)

        return bytes(combined)


def build_chapters_zip(chapters: list[Chapter]) -> bytes:
    """Seslendirilmiş bölümleri tek bir bellekte oluşturulmuş .zip dosyasında paketler."""
    ready_chapters = [ch for ch in chapters if ch.audio_bytes]
    if not ready_chapters:
        raise ValueError("ZIP paketi oluşturmak için hazır ses bölümü bulunamadı.")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for chapter in ready_chapters:
            assert chapter.audio_bytes is not None
            zf.writestr(chapter.filename, chapter.audio_bytes)
    return buffer.getvalue()
