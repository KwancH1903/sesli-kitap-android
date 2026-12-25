"""Belge okuyucuları (.txt, .pdf, .docx) ve genişletilebilir kayıt sistemi."""

from abc import ABC, abstractmethod
import io
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from pypdf import PdfReader

from core.models import PageRange


class BaseParser(ABC):
    """Tüm belge formatı okuyucularının uyması gereken temel arayüz."""

    supported_extensions: tuple[str, ...] = ()

    @abstractmethod
    def extract_text(
        self,
        data: bytes,
        filename: str,
        page_range: PageRange | None = None,
    ) -> str:
        """Ham dosya baytlarından düz metin çıkarır."""


class TxtParser(BaseParser):
    """Türkçe karakter kodlamalarını güvenle çözen düz metin okuyucu."""

    supported_extensions = (".txt",)
    _ENCODINGS = ("utf-8-sig", "utf-8", "cp1254", "iso-8859-9", "latin-1")

    def extract_text(
        self,
        data: bytes,
        filename: str,
        page_range: PageRange | None = None,
    ) -> str:
        del filename, page_range
        if not data:
            raise ValueError("Seçilen .txt dosyası boş görünüyor.")

        for encoding in self._ENCODINGS:
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")


class PdfParser(BaseParser):
    """Saf Python (pypdf) tabanlı PDF okuyucu; sayfa aralığını destekler."""

    supported_extensions = (".pdf",)

    def extract_text(
        self,
        data: bytes,
        filename: str,
        page_range: PageRange | None = None,
    ) -> str:
        if not data:
            raise ValueError(f"'{filename}' dosyası boş.")

        try:
            reader = PdfReader(io.BytesIO(data))
        except Exception as exc:
            raise ValueError(
                f"PDF dosyası açılamadı. Dosya bozuk veya desteklenmiyor olabilir: {exc}"
            ) from exc

        if reader.is_encrypted:
            try:
                decrypt_result = reader.decrypt("")
            except Exception as exc:
                raise ValueError(
                    "Bu PDF şifre korumalı olduğu için okunamadı."
                ) from exc
            if decrypt_result == 0:
                raise ValueError("Bu PDF şifre korumalı olduğu için okunamadı.")

        total_pages = len(reader.pages)
        if total_pages == 0:
            raise ValueError("PDF dosyasında okunabilir sayfa bulunamadı.")

        start_idx = 0
        end_idx = total_pages
        if page_range is not None:
            start_idx = max(0, page_range.start_page - 1)
            if page_range.end_page is not None:
                end_idx = min(total_pages, page_range.end_page)
            if start_idx >= end_idx:
                raise ValueError(
                    f"Geçersiz sayfa aralığı ({page_range.start_page}-{page_range.end_page}). "
                    f"PDF toplam {total_pages} sayfa."
                )

        pages_text: list[str] = []
        for idx in range(start_idx, end_idx):
            try:
                raw_page = reader.pages[idx].extract_text() or ""
            except Exception:
                raw_page = ""
            if raw_page.strip():
                pages_text.append(raw_page)

        combined = "\n\n".join(pages_text).strip()
        if not combined:
            raise ValueError(
                "Bu PDF içinden seçilebilir metin çıkarılamadı. "
                "Taranmış (resim) PDF olabilir; ücretsiz OCR desteği sonraki sürümde eklenecektir."
            )
        return combined


class DocxParser(BaseParser):
    """Standart kütüphane (zipfile + ElementTree) ile çalışan saf Python .docx okuyucu.

    lxml gerektirmediği için Android APK boyutunu küçük tutar ve derleme sorunu çıkarmaz.
    """

    supported_extensions = (".docx",)
    _W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def extract_text(
        self,
        data: bytes,
        filename: str,
        page_range: PageRange | None = None,
    ) -> str:
        del page_range
        if not data:
            raise ValueError(f"'{filename}' dosyası boş.")

        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" not in archive.namelist():
                    raise ValueError(
                        "Geçersiz .docx yapısı: word/document.xml bulunamadı."
                    )
                xml_bytes = archive.read("word/document.xml")
        except zipfile.BadZipFile as exc:
            raise ValueError(
                "Seçilen dosya geçerli bir .docx (Word) belgesi değil."
            ) from exc

        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            raise ValueError(f"Word belgesi XML yapısı okunamadı: {exc}") from exc

        body = root.find(f"{self._W_NS}body")
        search_root = body if body is not None else root

        paragraphs: list[str] = []
        for para in search_root.iter(f"{self._W_NS}p"):
            parts: list[str] = []
            for elem in para.iter():
                tag = elem.tag
                if tag == f"{self._W_NS}t" and elem.text:
                    parts.append(elem.text)
                elif tag == f"{self._W_NS}tab":
                    parts.append(" ")
                elif tag in (f"{self._W_NS}br", f"{self._W_NS}cr"):
                    parts.append("\n")
            line = "".join(parts).strip()
            if line:
                paragraphs.append(line)

        result = "\n\n".join(paragraphs).strip()
        if not result:
            raise ValueError(".docx dosyasında okunabilir metin bulunamadı.")
        return result


class ParserRegistry:
    """Yeni format okuyucularının (.epub, OCR PDF vb.) tek satırda eklendiği kayıt sınıfı.

    Gelecek sürüm eklenti noktaları:
    - EpubParser (TOC üzerinden gerçek bölüm çıkarma): registry.register(EpubParser())
    - OcrPdfParser (taranmış PDF'ler için ücretsiz OCR): registry.register(OcrPdfParser())
    """

    def __init__(self) -> None:
        self._parsers: dict[str, BaseParser] = {}

    def register(self, parser: BaseParser) -> None:
        for ext in parser.supported_extensions:
            self._parsers[ext.lower()] = parser

    def get_supported_extensions(self) -> list[str]:
        return sorted(ext.lstrip(".") for ext in self._parsers)

    def get_parser(self, filename: str) -> BaseParser:
        ext = Path(filename).suffix.lower()
        parser = self._parsers.get(ext)
        if parser is None:
            supported = ", ".join(sorted(self._parsers))
            raise ValueError(
                f"Desteklenmeyen dosya türü: '{ext or 'bilinmiyor'}'. "
                f"Desteklenen türler: {supported}"
            )
        return parser

    def extract_text(
        self,
        filename: str,
        data: bytes,
        page_range: PageRange | None = None,
    ) -> str:
        parser = self.get_parser(filename)
        return parser.extract_text(data=data, filename=filename, page_range=page_range)


default_registry = ParserRegistry()
default_registry.register(TxtParser())
default_registry.register(PdfParser())
default_registry.register(DocxParser())


def extract_text_from_file(
    filename: str,
    data: bytes,
    page_range: PageRange | None = None,
) -> str:
    """Varsayılan okuyucu kayıt sistemi üzerinden dosya metnini çıkarır."""
    return default_registry.extract_text(
        filename=filename,
        data=data,
        page_range=page_range,
    )
