"""Sesli Kitap Stüdyosu — Android telefon ve tablet uyumlu Flet 1.2.0 arayüzü."""

import asyncio
import os
from pathlib import Path
import tempfile

import flet as ft
import flet_audio as fta

from core.cleaner import clean_text
from core.models import Chapter, SplitMode
from core.parsers import extract_text_from_file
from core.splitter import (
    count_words,
    estimate_duration_seconds,
    format_duration,
    slugify_filename,
    split_into_chapters,
)
from core.tts_engine import (
    VOICE_OPTIONS,
    EdgeTTSEngine,
    build_chapters_zip,
    speed_to_rate_str,
)


def _get_temp_audio_dir() -> Path:
    """Android ve masaüstünde güvenli geçici ses klasörü döndürür."""
    base = (
        os.environ.get("FLET_APP_STORAGE_TEMP")
        or os.environ.get("FLET_APP_STORAGE_CACHE")
        or tempfile.gettempdir()
    )
    target = Path(base) / "sesli_kitap_audio"
    target.mkdir(parents=True, exist_ok=True)
    return target


class SesliKitapApp:
    """Telefon ve tablet ekranlarına uyarlanan sesli kitap dönüştürücü arayüzü."""

    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.engine = EdgeTTSEngine(max_retries=3, chunk_max_chars=2800)
        self.temp_dir = _get_temp_audio_dir()

        # Uygulama durumu
        self.input_mode: str = "file"
        self.loaded_filename: str = ""
        self.loaded_raw_text: str = ""
        self.chapters: list[Chapter] = []
        self.zip_bytes: bytes | None = None
        self.zip_path: str | None = None
        self.zip_filename: str = "sesli_kitap.zip"
        self.is_converting: bool = False
        self.is_previewing: bool = False
        self.cancel_event: asyncio.Event | None = None
        self.current_playing_label: str = ""
        self.current_audio_state: fta.AudioState = fta.AudioState.STOPPED

        # Flet 1.2.0 servis referansları (garbage collection önlemek için güçlü referans)
        self.file_picker = ft.FilePicker()
        self.wakelock = ft.Wakelock()
        self.share = ft.Share()
        self.clipboard = ft.Clipboard()
        self.audio = fta.Audio(
            autoplay=False,
            volume=1.0,
            playback_rate=1.0,
            release_mode=fta.ReleaseMode.STOP,
            on_state_change=self._on_audio_state_change,
        )
        self.page.services.extend(
            [
                self.file_picker,
                self.wakelock,
                self.share,
                self.clipboard,
                self.audio,
            ]
        )

        self._configure_page()
        self._build_controls()
        self._mount_layout()

    def _configure_page(self) -> None:
        self.page.title = "Sesli Kitap Stüdyosu"
        self.page.theme_mode = ft.ThemeMode.LIGHT
        self.page.theme = ft.Theme(color_scheme_seed=ft.Colors.INDIGO)
        self.page.dark_theme = ft.Theme(color_scheme_seed=ft.Colors.INDIGO)
        self.page.scroll = ft.ScrollMode.AUTO
        self.page.padding = ft.Padding.all(14)

        self.theme_button = ft.IconButton(
            icon=ft.Icons.DARK_MODE,
            tooltip="Açık / Koyu Tema",
            on_click=self._toggle_theme,
        )
        self.page.appbar = ft.AppBar(
            leading=ft.Icon(ft.Icons.HEADPHONES, color=ft.Colors.INDIGO_400),
            title=ft.Text(
                "Sesli Kitap Stüdyosu",
                weight=ft.FontWeight.BOLD,
                size=19,
            ),
            actions=[self.theme_button],
            center_title=False,
        )

    def _build_controls(self) -> None:
        # 1. Girdi modu seçici (Dosya vs Düz Metin)
        self.input_mode_selector = ft.SegmentedButton(
            selected={"file"},
            allow_multiple_selection=False,
            allow_empty_selection=False,
            segments=[
                ft.Segment(
                    value="file",
                    label=ft.Text("Dosya Yükle"),
                    icon=ft.Icon(ft.Icons.UPLOAD_FILE),
                ),
                ft.Segment(
                    value="text",
                    label=ft.Text("Metin Yapıştır"),
                    icon=ft.Icon(ft.Icons.EDIT_NOTE),
                ),
            ],
            on_change=self._on_input_mode_change,
        )

        self.book_title_field = ft.TextField(
            label="Kitap / Çıktı Adı (isteğe bağlı)",
            hint_text="Örn: Suç ve Ceza",
            prefix_icon=ft.Icons.MENU_BOOK,
            dense=True,
        )

        # Dosya yükleme paneli
        self.pick_file_btn = ft.FilledButton(
            content="Belge Seç (.pdf, .docx, .txt)",
            icon=ft.Icons.FOLDER_OPEN,
            on_click=self._handle_pick_file,
        )
        self.file_info_text = ft.Text(
            "Henüz dosya seçilmedi. PDF, Word (.docx) veya TXT belgesi yükleyebilirsiniz.",
            size=13,
            color=ft.Colors.ON_SURFACE_VARIANT,
        )
        self.file_preview_text = ft.Text(
            "",
            size=12,
            color=ft.Colors.ON_SURFACE_VARIANT,
            max_lines=4,
            overflow=ft.TextOverflow.ELLIPSIS,
            visible=False,
        )
        self.file_panel = ft.Column(
            spacing=10,
            controls=[
                ft.Row(
                    wrap=True,
                    spacing=8,
                    controls=[self.pick_file_btn],
                ),
                ft.Container(
                    padding=ft.Padding.all(12),
                    border_radius=ft.BorderRadius.all(10),
                    bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
                    border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
                    content=ft.Column(
                        spacing=6,
                        controls=[self.file_info_text, self.file_preview_text],
                    ),
                ),
            ],
        )

        # Metin yapıştırma paneli
        self.paste_text_field = ft.TextField(
            label="Seslendirilecek metin",
            hint_text="Kitap bölümü, makale veya notlarınızı buraya yapıştırın...",
            multiline=True,
            min_lines=6,
            max_lines=10,
            on_change=self._on_pasted_text_change,
        )
        self.paste_stats_text = ft.Text(
            "0 kelime",
            size=12,
            color=ft.Colors.ON_SURFACE_VARIANT,
        )
        self.paste_panel = ft.Column(
            spacing=8,
            visible=False,
            controls=[
                self.paste_text_field,
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.OutlinedButton(
                                    content="Panodan Yapıştır",
                                    icon=ft.Icons.CONTENT_PASTE,
                                    on_click=self._handle_paste_clipboard,
                                ),
                                ft.TextButton(
                                    content="Temizle",
                                    icon=ft.Icons.CLEAR,
                                    on_click=self._handle_clear_text,
                                ),
                            ],
                        ),
                        self.paste_stats_text,
                    ],
                ),
            ],
        )

        self.smart_clean_switch = ft.Switch(
            label="Akıllı metin temizleme (tire birleştirme, sayfa no, boşluk)",
            value=True,
            on_change=self._on_settings_change,
        )
        self.inspect_chapters_btn = ft.TextButton(
            content="Temizlenmiş Bölümleri İncele",
            icon=ft.Icons.VISIBILITY,
            on_click=self._handle_inspect_chapters,
        )

        # 2. Ses, hız ve bölümleme ayarları
        self.voice_dropdown = ft.Dropdown(
            label="Doğal Ses (Microsoft Neural)",
            leading_icon=ft.Icons.RECORD_VOICE_OVER,
            value=VOICE_OPTIONS[0].id,
            expand=True,
            options=[
                ft.DropdownOption(key=voice.id, text=voice.label)
                for voice in VOICE_OPTIONS
            ],
            on_select=self._on_settings_change,
        )

        self.speed_label = ft.Text(
            "Okuma Hızı: 1.00x (+0%)",
            weight=ft.FontWeight.W_600,
            size=14,
        )
        self.speed_slider = ft.Slider(
            min=0.75,
            max=1.50,
            divisions=15,
            value=1.00,
            label="{value}x",
            on_change=self._on_speed_change,
        )

        self.split_mode_group = ft.RadioGroup(
            value=SplitMode.AUTO_HEADING.value,
            on_change=self._on_split_mode_change,
            content=ft.Column(
                spacing=2,
                controls=[
                    ft.Radio(
                        value=SplitMode.AUTO_HEADING.value,
                        label="1) Otomatik başlık algılama (Bölüm, Kısım, Chapter, Part)",
                    ),
                    ft.Radio(
                        value=SplitMode.WORD_COUNT.value,
                        label="2) Kelime sayısına göre böl (paragraf bütünlüğünü korur)",
                    ),
                    ft.Radio(
                        value=SplitMode.SINGLE.value,
                        label="3) Tek parça (bölmeden tek .mp3)",
                    ),
                ],
            ),
        )

        self.word_limit_label = ft.Text(
            "Bölüm Başına Hedef: 1500 kelime (≈ 10 dk)",
            size=13,
            weight=ft.FontWeight.W_500,
        )
        self.word_limit_slider = ft.Slider(
            min=500,
            max=3000,
            divisions=10,
            value=1500,
            label="{value} kelime",
            on_change=self._on_word_limit_change,
        )
        self.word_limit_container = ft.Container(
            visible=False,
            padding=ft.Padding.only(left=8, right=8, top=4, bottom=4),
            border_radius=ft.BorderRadius.all(8),
            bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
            content=ft.Column(
                spacing=0,
                controls=[self.word_limit_label, self.word_limit_slider],
            ),
        )

        # 3. Kontrol, önizleme ve ilerleme paneli
        self.summary_badge = ft.Text(
            "Metin girildiğinde tahmini bölüm sayısı ve süre burada görünür.",
            size=13,
            color=ft.Colors.ON_SURFACE_VARIANT,
        )
        self.preview_btn = ft.OutlinedButton(
            content="1. Bölümü Hızlı Önizle",
            icon=ft.Icons.PREVIEW,
            on_click=self._handle_preview,
        )
        self.convert_btn = ft.FilledButton(
            content="Sesli Kitaba Çevir (.mp3)",
            icon=ft.Icons.GRAPHIC_EQ,
            on_click=self._handle_convert,
        )
        self.cancel_btn = ft.OutlinedButton(
            content="Durdur",
            icon=ft.Icons.STOP,
            visible=False,
            on_click=self._handle_cancel,
        )

        self.progress_bar = ft.ProgressBar(value=0.0, bar_height=8)
        self.progress_percent_text = ft.Text(
            "%0",
            size=12,
            weight=ft.FontWeight.BOLD,
            color=ft.Colors.PRIMARY,
        )
        self.status_text = ft.Text(
            "Hazır.",
            size=13,
            color=ft.Colors.ON_SURFACE_VARIANT,
        )
        self.progress_container = ft.Container(
            visible=False,
            padding=ft.Padding.all(12),
            border_radius=ft.BorderRadius.all(10),
            bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            self.status_text,
                            self.progress_percent_text,
                        ],
                    ),
                    self.progress_bar,
                    ft.Text(
                        "İpucu: Uzun çevirilerde ekranın kapanmaması otomatik olarak engellenir.",
                        size=11,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                ],
            ),
        )

        # Mini uygulama içi oynatıcı (önizleme + üretilen bölümleri dinleme)
        self.player_track_text = ft.Text(
            "Çalan parça yok",
            size=13,
            weight=ft.FontWeight.W_600,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
            expand=True,
        )
        self.player_toggle_btn = ft.IconButton(
            icon=ft.Icons.PLAY_ARROW,
            tooltip="Oynat / Duraklat",
            on_click=self._handle_player_toggle,
        )
        self.player_stop_btn = ft.IconButton(
            icon=ft.Icons.STOP,
            tooltip="Durdur",
            on_click=self._handle_player_stop,
        )
        self.mini_player_container = ft.Container(
            visible=False,
            padding=ft.Padding.symmetric(horizontal=12, vertical=6),
            border_radius=ft.BorderRadius.all(10),
            bgcolor=ft.Colors.PRIMARY_CONTAINER,
            content=ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.VOLUME_UP,
                        color=ft.Colors.ON_PRIMARY_CONTAINER,
                        size=20,
                    ),
                    self.player_track_text,
                    self.player_toggle_btn,
                    self.player_stop_btn,
                ],
            ),
        )

        # 4. Çıktı listesi ve toplu ZIP indirme
        self.save_zip_btn = ft.FilledButton(
            content="Tüm Bölümleri Toplu İndir (.zip)",
            icon=ft.Icons.FOLDER_ZIP,
            on_click=self._handle_save_zip,
        )
        self.share_zip_btn = ft.OutlinedButton(
            content="ZIP Paylaş",
            icon=ft.Icons.SHARE,
            on_click=self._handle_share_zip,
        )
        self.zip_actions_row = ft.Row(
            visible=False,
            wrap=True,
            spacing=8,
            controls=[self.save_zip_btn, self.share_zip_btn],
        )
        self.outputs_column = ft.Column(
            spacing=10,
            controls=[
                ft.Text(
                    "Seslendirilen bölümler burada listelenir. Her bölümü dinleyebilir, "
                    "tek tek .mp3 olarak kaydedebilir veya birden fazla bölüm olduğunda "
                    "tek tıkla .zip olarak indirebilirsiniz.",
                    size=13,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                )
            ],
        )

    def _make_card(self, title: str, icon: ft.IconData, body: list[ft.Control]) -> ft.Card:
        return ft.Card(
            elevation=1,
            shape=ft.RoundedRectangleBorder(radius=14),
            content=ft.Container(
                padding=ft.Padding.all(16),
                content=ft.Column(
                    spacing=12,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.Icon(icon, color=ft.Colors.PRIMARY, size=22),
                                ft.Text(
                                    title,
                                    size=16,
                                    weight=ft.FontWeight.BOLD,
                                ),
                            ],
                        ),
                        ft.Divider(height=1),
                        *body,
                    ],
                ),
            ),
        )

    def _mount_layout(self) -> None:
        input_card = self._make_card(
            "1. Kitap / Belge Girdisi",
            ft.Icons.DESCRIPTION,
            [
                self.input_mode_selector,
                self.book_title_field,
                self.file_panel,
                self.paste_panel,
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    controls=[
                        self.smart_clean_switch,
                        self.inspect_chapters_btn,
                    ],
                ),
            ],
        )

        settings_card = self._make_card(
            "2. Ses, Hız ve Bölüm Ayarları",
            ft.Icons.SPEED,
            [
                ft.Row(controls=[self.voice_dropdown]),
                ft.Column(
                    spacing=0,
                    controls=[self.speed_label, self.speed_slider],
                ),
                ft.Text(
                    "Bölüm Ayırma Modu",
                    weight=ft.FontWeight.W_600,
                    size=14,
                ),
                self.split_mode_group,
                self.word_limit_container,
            ],
        )

        control_card = self._make_card(
            "3. Önizleme ve Dönüştürme",
            ft.Icons.GRAPHIC_EQ,
            [
                self.summary_badge,
                ft.Row(
                    wrap=True,
                    spacing=10,
                    controls=[
                        self.preview_btn,
                        self.convert_btn,
                        self.cancel_btn,
                    ],
                ),
                self.progress_container,
                self.mini_player_container,
            ],
        )

        output_card = self._make_card(
            "4. Hazır Ses Dosyaları (.mp3 / .zip)",
            ft.Icons.AUDIO_FILE,
            [
                self.zip_actions_row,
                self.outputs_column,
            ],
        )

        left_column = ft.Column(
            col={"xs": 12, "lg": 6},
            spacing=14,
            controls=[input_card, settings_card],
        )
        right_column = ft.Column(
            col={"xs": 12, "lg": 6},
            spacing=14,
            controls=[control_card, output_card],
        )

        self.page.add(
            ft.SafeArea(
                content=ft.Container(
                    padding=ft.Padding.only(bottom=28),
                    content=ft.ResponsiveRow(
                        spacing=14,
                        run_spacing=14,
                        controls=[left_column, right_column],
                    ),
                )
            )
        )

    # ------------------------------------------------------------------
    # Yardımcı metotlar
    # ------------------------------------------------------------------
    def _notify(self, message: str, is_error: bool = False) -> None:
        bar = ft.SnackBar(
            content=ft.Text(message),
            bgcolor=ft.Colors.RED_600 if is_error else None,
            show_close_icon=True,
        )
        self.page.show_dialog(bar)
        self.page.update()

    def _get_raw_text(self) -> str:
        if self.input_mode == "file":
            return self.loaded_raw_text
        return self.paste_text_field.value or ""

    def _get_book_title(self) -> str:
        custom = (self.book_title_field.value or "").strip()
        if custom:
            return custom
        if self.input_mode == "file" and self.loaded_filename:
            return Path(self.loaded_filename).stem
        return "sesli_kitap"

    def _get_prepared_text(self) -> str:
        raw = self._get_raw_text()
        if not raw.strip():
            return ""
        return clean_text(raw) if self.smart_clean_switch.value else raw.strip()

    def _get_split_mode(self) -> SplitMode:
        raw_value = self.split_mode_group.value or SplitMode.AUTO_HEADING.value
        return SplitMode(raw_value)

    def _get_speed(self) -> float:
        return round(float(self.speed_slider.value or 1.0), 2)

    def _get_word_limit(self) -> int:
        return int(round(float(self.word_limit_slider.value or 1500)))

    def _build_chapters_snapshot(self) -> list[Chapter]:
        prepared = self._get_prepared_text()
        if not prepared:
            return []
        return split_into_chapters(
            text=prepared,
            mode=self._get_split_mode(),
            max_words=self._get_word_limit(),
            book_title=self._get_book_title(),
        )

    def _refresh_summary_badge(self) -> None:
        raw = self._get_raw_text()
        if not raw.strip():
            self.summary_badge.value = (
                "Metin girildiğinde tahmini bölüm sayısı ve süre burada görünür."
            )
            return
        total_words = count_words(self._get_prepared_text())
        est_sec = estimate_duration_seconds(total_words, speed=self._get_speed())
        chapters = self._build_chapters_snapshot()
        self.summary_badge.value = (
            f"Toplam {total_words} kelime  •  {len(chapters)} bölüm  •  "
            f"Tahmini süre: {format_duration(est_sec)} ({self._get_speed():.2f}x)"
        )

    def _set_busy_ui(self, busy: bool, preview_only: bool = False) -> None:
        self.is_converting = busy and not preview_only
        self.is_previewing = busy and preview_only
        self.convert_btn.disabled = busy
        self.preview_btn.disabled = busy
        self.pick_file_btn.disabled = busy
        self.cancel_btn.visible = self.is_converting
        self.progress_container.visible = self.is_converting or self.is_previewing
        self.page.update()

    def _write_temp_audio(self, filename: str, data: bytes) -> str:
        safe_name = filename.replace("/", "_").replace("\\", "_")
        file_path = self.temp_dir / safe_name
        file_path.write_bytes(data)
        return str(file_path)

    async def _play_audio_path(self, file_path: str, label: str) -> None:
        try:
            await self.audio.release()
        except Exception:
            pass
        self.current_playing_label = label
        self.player_track_text.value = label
        self.player_toggle_btn.icon = ft.Icons.PAUSE
        self.mini_player_container.visible = True
        self.audio.src = file_path
        self.page.update()
        await asyncio.sleep(0.05)
        await self.audio.play()

    def _render_outputs(self) -> None:
        ready_chapters = [ch for ch in self.chapters if ch.audio_bytes]
        self.zip_actions_row.visible = len(ready_chapters) >= 2

        if not self.chapters:
            self.outputs_column.controls = [
                ft.Text(
                    "Henüz oluşturulmuş bölüm yok.",
                    size=13,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                )
            ]
            return

        rows: list[ft.Control] = []
        speed = self._get_speed()
        for ch in self.chapters:
            est_sec = estimate_duration_seconds(ch.word_count, speed=speed)
            is_ready = bool(ch.audio_bytes)
            status_icon = (
                ft.Icon(ft.Icons.CHECK_CIRCLE, color=ft.Colors.GREEN_700, size=20)
                if is_ready
                else ft.Icon(ft.Icons.HOURGLASS_TOP, color=ft.Colors.GREY_500, size=20)
            )
            status_text = (
                f"Hazır ({len(ch.audio_bytes or b'') / 1024:.0f} KB)"
                if is_ready
                else "Bekliyor"
            )

            actions: list[ft.Control] = []
            if is_ready:
                actions = [
                    ft.TextButton(
                        content="Dinle",
                        icon=ft.Icons.PLAY_ARROW,
                        on_click=self._make_play_handler(ch),
                    ),
                    ft.OutlinedButton(
                        content="Kaydet (.mp3)",
                        icon=ft.Icons.SAVE_ALT,
                        on_click=self._make_save_chapter_handler(ch),
                    ),
                    ft.IconButton(
                        icon=ft.Icons.SHARE,
                        tooltip="Paylaş",
                        on_click=self._make_share_chapter_handler(ch),
                    ),
                ]

            rows.append(
                ft.Container(
                    padding=ft.Padding.all(12),
                    border_radius=ft.BorderRadius.all(10),
                    border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
                    bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Row(
                                vertical_alignment=ft.CrossAxisAlignment.START,
                                controls=[
                                    status_icon,
                                    ft.Column(
                                        spacing=2,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                f"{ch.index}. {ch.title}",
                                                weight=ft.FontWeight.W_600,
                                                size=14,
                                            ),
                                            ft.Text(
                                                f"{ch.word_count} kelime • ≈ {format_duration(est_sec)} • {status_text}",
                                                size=12,
                                                color=ft.Colors.ON_SURFACE_VARIANT,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            *(
                                [ft.Row(wrap=True, spacing=8, controls=actions)]
                                if actions
                                else []
                            ),
                        ],
                    ),
                )
            )
        self.outputs_column.controls = rows

    def _make_play_handler(self, chapter: Chapter):
        async def _handler(_: ft.Event[ft.TextButton]) -> None:
            if not chapter.file_path and chapter.audio_bytes:
                chapter.file_path = self._write_temp_audio(
                    chapter.filename, chapter.audio_bytes
                )
            if chapter.file_path:
                try:
                    await self._play_audio_path(
                        chapter.file_path, f"{chapter.index}. {chapter.title}"
                    )
                except Exception as exc:
                    self._notify(f"Ses oynatılamadı: {exc}", is_error=True)

        return _handler

    def _make_save_chapter_handler(self, chapter: Chapter):
        async def _handler(_: ft.Event[ft.OutlinedButton]) -> None:
            if not chapter.audio_bytes:
                return
            try:
                saved_path = await self.file_picker.save_file(
                    dialog_title=f"Bölümü Kaydet: {chapter.filename}",
                    file_name=chapter.filename,
                    file_type=ft.FilePickerFileType.CUSTOM,
                    allowed_extensions=["mp3"],
                    src_bytes=chapter.audio_bytes,
                )
                if saved_path:
                    self._notify(f"Kaydedildi: {chapter.filename}")
                else:
                    self._notify("Kaydetme iptal edildi.")
            except Exception as exc:
                self._notify(f"Kaydetme hatası: {exc}", is_error=True)

        return _handler

    def _make_share_chapter_handler(self, chapter: Chapter):
        async def _handler(_: ft.Event[ft.IconButton]) -> None:
            if not chapter.audio_bytes:
                return
            try:
                if not chapter.file_path:
                    chapter.file_path = self._write_temp_audio(
                        chapter.filename, chapter.audio_bytes
                    )
                await self.share.share_files(
                    [ft.ShareFile.from_path(chapter.file_path, name=chapter.filename)],
                    title=chapter.title,
                    text=f"{chapter.title} ({chapter.filename})",
                )
            except Exception as exc:
                self._notify(f"Paylaşım hatası: {exc}", is_error=True)

        return _handler

    # ------------------------------------------------------------------
    # Olay dinleyicileri
    # ------------------------------------------------------------------
    def _toggle_theme(self, _: ft.Event[ft.IconButton]) -> None:
        if self.page.theme_mode == ft.ThemeMode.LIGHT:
            self.page.theme_mode = ft.ThemeMode.DARK
            self.theme_button.icon = ft.Icons.LIGHT_MODE
        else:
            self.page.theme_mode = ft.ThemeMode.LIGHT
            self.theme_button.icon = ft.Icons.DARK_MODE
        self.page.update()

    def _on_input_mode_change(self, e: ft.Event[ft.SegmentedButton]) -> None:
        selected = e.control.selected
        self.input_mode = "text" if "text" in selected else "file"
        self.file_panel.visible = self.input_mode == "file"
        self.paste_panel.visible = self.input_mode == "text"
        self._refresh_summary_badge()
        self.page.update()

    def _on_pasted_text_change(self, _: ft.Event[ft.TextField]) -> None:
        words = count_words(self.paste_text_field.value or "")
        self.paste_stats_text.value = f"{words} kelime"
        self._refresh_summary_badge()
        self.page.update()

    def _on_settings_change(self, _: object) -> None:
        self._refresh_summary_badge()
        self.page.update()

    def _on_speed_change(self, e: ft.Event[ft.Slider]) -> None:
        speed = round(float(e.control.value or 1.0), 2)
        rate = speed_to_rate_str(speed)
        self.speed_label.value = f"Okuma Hızı: {speed:.2f}x ({rate})"
        self._refresh_summary_badge()
        self.page.update()

    def _on_split_mode_change(self, e: ft.Event[ft.RadioGroup]) -> None:
        self.word_limit_container.visible = e.control.value == SplitMode.WORD_COUNT.value
        self._refresh_summary_badge()
        self.page.update()

    def _on_word_limit_change(self, e: ft.Event[ft.Slider]) -> None:
        limit = int(round(float(e.control.value or 1500)))
        est_min = max(1, round(limit / 145))
        self.word_limit_label.value = (
            f"Bölüm Başına Hedef: {limit} kelime (≈ {est_min} dk)"
        )
        self._refresh_summary_badge()
        self.page.update()

    def _on_audio_state_change(self, e: fta.AudioStateChangeEvent) -> None:
        self.current_audio_state = e.state
        if e.state == fta.AudioState.PLAYING:
            self.player_toggle_btn.icon = ft.Icons.PAUSE
        else:
            self.player_toggle_btn.icon = ft.Icons.PLAY_ARROW
        self.page.update()

    async def _handle_pick_file(self, _: ft.Event[ft.FilledButton]) -> None:
        try:
            files = await self.file_picker.pick_files(
                dialog_title="PDF, Word (.docx) veya TXT dosyası seçin",
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["pdf", "docx", "txt"],
                allow_multiple=False,
                with_data=True,
            )
            if not files:
                return

            picked = files[0]
            file_bytes = picked.bytes
            if file_bytes is None and picked.path:
                file_bytes = Path(picked.path).read_bytes()
            if not file_bytes:
                raise ValueError(
                    "Dosya içeriği okunamadı. Lütfen dosyayı tekrar seçin."
                )

            extracted = extract_text_from_file(picked.name, file_bytes)
            self.loaded_filename = picked.name
            self.loaded_raw_text = extracted

            if not (self.book_title_field.value or "").strip():
                self.book_title_field.value = Path(picked.name).stem

            cleaned = clean_text(extracted)
            words = count_words(cleaned)
            size_kb = max(1, round(len(file_bytes) / 1024))
            self.file_info_text.value = (
                f"Seçilen: {picked.name} ({size_kb} KB) • {words} kelime"
            )
            self.file_preview_text.value = (
                cleaned[:260] + ("..." if len(cleaned) > 260 else "")
            )
            self.file_preview_text.visible = True
            self._refresh_summary_badge()
            self._notify(f"Dosya yüklendi: {picked.name}")
        except Exception as exc:
            self._notify(str(exc), is_error=True)

    async def _handle_paste_clipboard(self, _: ft.Event[ft.OutlinedButton]) -> None:
        try:
            clip = await self.clipboard.get()
            if not clip:
                self._notify("Panoda yapıştırılacak metin bulunamadı.")
                return
            self.paste_text_field.value = clip
            self.paste_stats_text.value = f"{count_words(clip)} kelime"
            self._refresh_summary_badge()
            self.page.update()
        except Exception as exc:
            self._notify(f"Pano okunamadı: {exc}", is_error=True)

    def _handle_clear_text(self, _: ft.Event[ft.TextButton]) -> None:
        self.paste_text_field.value = ""
        self.paste_stats_text.value = "0 kelime"
        self._refresh_summary_badge()
        self.page.update()

    def _handle_inspect_chapters(self, _: ft.Event[ft.TextButton]) -> None:
        chapters = self._build_chapters_snapshot()
        if not chapters:
            self._notify("Önce bir dosya yükleyin veya metin yapıştırın.", is_error=True)
            return

        speed = self._get_speed()
        lines: list[ft.Control] = []
        for ch in chapters[:30]:
            est_sec = estimate_duration_seconds(ch.word_count, speed=speed)
            lines.append(
                ft.Text(
                    f"• {ch.index}. {ch.title} — {ch.word_count} kelime (≈ {format_duration(est_sec)})",
                    size=13,
                )
            )
        if len(chapters) > 30:
            lines.append(
                ft.Text(
                    f"... ve {len(chapters) - 30} bölüm daha.",
                    size=12,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                )
            )

        sample_text = chapters[0].text[:350]
        if len(chapters[0].text) > 350:
            sample_text += "..."

        dialog = ft.AlertDialog(
            title=ft.Text(f"Bölüm Önizlemesi ({len(chapters)} bölüm)"),
            content=ft.Column(
                spacing=8,
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    *lines,
                    ft.Divider(height=8),
                    ft.Text(
                        "1. Bölüm Başlangıcı (Temizlenmiş):",
                        weight=ft.FontWeight.BOLD,
                        size=13,
                    ),
                    ft.Text(sample_text, size=12, color=ft.Colors.ON_SURFACE_VARIANT),
                ],
            ),
            actions=[
                ft.TextButton(
                    content="Kapat",
                    on_click=lambda _: self.page.pop_dialog(),
                )
            ],
        )
        self.page.show_dialog(dialog)
        self.page.update()

    async def _handle_preview(self, _: ft.Event[ft.OutlinedButton]) -> None:
        if self.is_converting or self.is_previewing:
            return
        chapters = self._build_chapters_snapshot()
        if not chapters:
            self._notify("Önizleme için önce dosya yükleyin veya metin yapıştırın.", is_error=True)
            return

        voice_id = self.voice_dropdown.value or VOICE_OPTIONS[0].id
        speed = self._get_speed()
        self._set_busy_ui(True, preview_only=True)
        self.progress_bar.value = None
        self.progress_percent_text.value = "..."
        self.status_text.value = "İlk bölüm için hızlı ses önizlemesi hazırlanıyor..."
        self.page.update()

        try:
            mp3_bytes = await self.engine.synthesize_preview(
                text=chapters[0].text,
                voice_id=voice_id,
                speed=speed,
                max_words=75,
            )
            preview_path = self._write_temp_audio("onizleme_bolum_1.mp3", mp3_bytes)
            await self._play_audio_path(
                preview_path, f"Önizleme — {chapters[0].title}"
            )
            self._notify("1. bölüm önizlemesi oynatılıyor.")
        except Exception as exc:
            self._notify(f"Önizleme hatası: {exc}", is_error=True)
        finally:
            self.progress_bar.value = 0.0
            self.progress_percent_text.value = "%0"
            self.status_text.value = "Hazır."
            self._set_busy_ui(False)

    async def _handle_convert(self, _: ft.Event[ft.FilledButton]) -> None:
        if self.is_converting or self.is_previewing:
            return

        chapters = self._build_chapters_snapshot()
        if not chapters:
            self._notify("Lütfen önce bir dosya yükleyin veya metin yapıştırın.", is_error=True)
            return

        self.chapters = chapters
        self.zip_bytes = None
        self.zip_path = None
        self.zip_filename = f"{slugify_filename(self._get_book_title())}_sesli_kitap.zip"
        self.cancel_event = asyncio.Event()
        self._render_outputs()

        voice_id = self.voice_dropdown.value or VOICE_OPTIONS[0].id
        speed = self._get_speed()
        total_chapters = len(self.chapters)

        self._set_busy_ui(True, preview_only=False)
        self.progress_bar.value = 0.0
        self.progress_percent_text.value = "%0"
        self.status_text.value = f"Başlatılıyor ({total_chapters} bölüm)..."
        self.page.update()

        try:
            await self.wakelock.enable()
        except Exception:
            pass

        completed_count = 0
        try:
            for idx, chapter in enumerate(self.chapters, start=1):
                if self.cancel_event.is_set():
                    raise asyncio.CancelledError()

                def _on_chunk_progress(done: int, total: int, _idx: int = idx) -> None:
                    ratio = ((_idx - 1) + (done / max(1, total))) / max(1, total_chapters)
                    self.progress_bar.value = min(1.0, ratio)
                    self.progress_percent_text.value = f"%{int(round(ratio * 100))}"
                    self.status_text.value = (
                        f"Bölüm {_idx}/{total_chapters} ({done}/{total} parça): {chapter.title}"
                    )
                    self.page.update()

                self.status_text.value = f"Bölüm {idx}/{total_chapters}: {chapter.title}"
                self.page.update()

                audio_bytes = await self.engine.synthesize_chapter(
                    chapter=chapter,
                    voice_id=voice_id,
                    speed=speed,
                    cancel_event=self.cancel_event,
                    on_chunk_progress=_on_chunk_progress,
                )
                chapter.audio_bytes = audio_bytes
                chapter.file_path = self._write_temp_audio(chapter.filename, audio_bytes)
                completed_count += 1
                self._render_outputs()
                self.page.update()

            if len(self.chapters) >= 2:
                self.status_text.value = "Toplu .zip paketi hazırlanıyor..."
                self.page.update()
                self.zip_bytes = build_chapters_zip(self.chapters)
                self.zip_path = self._write_temp_audio(self.zip_filename, self.zip_bytes)

            self.progress_bar.value = 1.0
            self.progress_percent_text.value = "%100"
            self.status_text.value = f"Tamamlandı! {completed_count} bölüm hazır."
            self._notify(f"Sesli kitap hazır ({completed_count} bölüm).")
        except asyncio.CancelledError:
            self.status_text.value = (
                f"Durduruldu ({completed_count}/{total_chapters} bölüm tamamlandı)."
            )
            self._notify("Dönüştürme durduruldu; biten bölümler korundu.")
        except Exception as exc:
            self.status_text.value = f"Hata: {exc}"
            self._notify(f"Hata oluştu: {exc}", is_error=True)
        finally:
            try:
                await self.wakelock.disable()
            except Exception:
                pass
            if completed_count >= 2 and self.zip_bytes is None:
                try:
                    self.zip_bytes = build_chapters_zip(self.chapters)
                    self.zip_path = self._write_temp_audio(
                        self.zip_filename, self.zip_bytes
                    )
                except Exception:
                    pass
            self._render_outputs()
            self._set_busy_ui(False)

    def _handle_cancel(self, _: ft.Event[ft.OutlinedButton]) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.status_text.value = "Durduruluyor..."
            self.cancel_btn.disabled = True
            self.page.update()

    async def _handle_save_zip(self, _: ft.Event[ft.FilledButton]) -> None:
        try:
            if not self.zip_bytes:
                self.zip_bytes = build_chapters_zip(self.chapters)
            saved_path = await self.file_picker.save_file(
                dialog_title="Tüm Bölümleri ZIP Olarak Kaydet",
                file_name=self.zip_filename,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["zip"],
                src_bytes=self.zip_bytes,
            )
            if saved_path:
                self._notify(f"ZIP kaydedildi: {self.zip_filename}")
            else:
                self._notify("ZIP kaydetme iptal edildi.")
        except Exception as exc:
            self._notify(f"ZIP kaydetme hatası: {exc}", is_error=True)

    async def _handle_share_zip(self, _: ft.Event[ft.OutlinedButton]) -> None:
        try:
            if not self.zip_bytes:
                self.zip_bytes = build_chapters_zip(self.chapters)
            if not self.zip_path:
                self.zip_path = self._write_temp_audio(self.zip_filename, self.zip_bytes)
            await self.share.share_files(
                [ft.ShareFile.from_path(self.zip_path, name=self.zip_filename)],
                title=self._get_book_title(),
                text=f"{self._get_book_title()} — Tüm Sesli Kitap Bölümleri (.zip)",
            )
        except Exception as exc:
            self._notify(f"ZIP paylaşım hatası: {exc}", is_error=True)

    async def _handle_player_toggle(self, _: ft.Event[ft.IconButton]) -> None:
        try:
            if self.current_audio_state == fta.AudioState.PLAYING:
                await self.audio.pause()
            else:
                await self.audio.resume()
        except Exception as exc:
            self._notify(f"Oynatıcı hatası: {exc}", is_error=True)

    async def _handle_player_stop(self, _: ft.Event[ft.IconButton]) -> None:
        try:
            await self.audio.release()
        except Exception:
            pass
        self.mini_player_container.visible = False
        self.player_toggle_btn.icon = ft.Icons.PLAY_ARROW
        self.page.update()


def main(page: ft.Page) -> None:
    SesliKitapApp(page)


if __name__ == "__main__":
    ft.run(main)
