# Sesli Kitap Stüdyosu (Android Telefon & Tablet)

E-kitapları (`.pdf`, `.docx`, `.txt`) ve yapıştırılan düz metinleri **%100 ücretsiz** Microsoft Neural sesleriyle (`edge-tts`) doğal Türkçe veya İngilizce sesli kitaba (`.mp3`) dönüştüren, telefon ve tablet ekranlarına tam uyumlu Android uygulaması.

## Özellikler (MVP)

- **Girdi Desteği:** `.pdf`, `.docx`, `.txt` dosya seçimi + doğrudan düz metin yapıştırma ve panodan yapıştırma.
- **Akıllı Metin Temizleme:** Satır sonunda tireyle bölünen kelimeleri birleştirme, tek başına duran sayfa numaralarını ve gereksiz boşlukları temizleme.
- **Doğal Ses Seçimi (`edge-tts`):** Türkçe (`tr-TR-EmelNeural`, `tr-TR-AhmetNeural`) ve İngilizce (`en-US-AriaNeural`, `en-US-GuyNeural`, `en-GB-SoniaNeural`, `en-GB-RyanNeural`).
- **Okuma Hızı Ayarı:** `0.75x` – `1.50x` arası hassas hız kontrolü.
- **3 Bölüm Ayırma Modu:**
  1. Otomatik başlık algılama (`Bölüm`, `Kısım`, `Chapter`, `Part`, `1. Bölüm`, `Birinci Bölüm`)
  2. Paragraf bütünlüğünü bozmadan kelime sayısına göre bölme (ör. 1500 kelime ≈ 10 dk)
  3. Tek parça (bölmeden)
- **Çıktı ve Oynatıcı:** Hızlı 1. bölüm önizlemesi, ilerleme göstergesi, uygulama içi mini oynatıcı, tek tek `.mp3` kaydetme/paylaşma ve birden fazla bölüm oluştuğunda tek tıkla toplu `.zip` indirme.

## Android Telefon & Tablete Kurulum

1. Bu deponun **Releases** sayfasına girin.
2. En güncel sürüm altındaki **`sesli_kitap.apk`** dosyasına dokunup indirin.
3. İndirilen dosyayı açın; ilk seferde sorulursa **"Bu kaynaktan izin ver / Bilinmeyen uygulamaları yükle"** ayarını onaylayın.
4. Uzun kitap dönüşümleri için kurulumdan sonra **Ayarlar → Uygulamalar → Sesli Kitap Stüdyosu → Pil → Kısıtlamasız** seçeneğini açmanız önerilir. (Uygulama dönüştürme sırasında `Wakelock` ile ekranın kapanmasını zaten engeller.)

## Modüler Yapı ve Gelecek Geliştirmeler

```text
src/
├── main.py              # Telefon & tablet uyumlu Flet 1.2.0 arayüzü
├── assets/icon.svg      # Uyarlanabilir Android uygulama simgesi
└── core/
    ├── models.py        # Veri modelleri (PageRange ve PlaybackBookmark dahil)
    ├── parsers.py       # .txt, .pdf, .docx okuyucuları ve ParserRegistry
    ├── cleaner.py       # Akıllı Türkçe/İngilizce metin temizleyici
    ├── splitter.py      # Bölüm ayırma ve süre tahmini
    └── tts_engine.py    # edge-tts akışı, yeniden deneme ve ZIP paketleyici
```

- **`.epub` desteği:** `src/core/parsers.py` içinde `BaseParser` alt sınıfı yazılıp `default_registry.register(...)` ile bağlanır.
- **PDF sayfa aralığı:** `PageRange` ve `PdfParser` tarafı hazırdır; arayüze sayfa numarası alanları eklenerek açılabilir.
- **Kaldığı yeri hatırlayan & uyku zamanlayıcılı oynatıcı:** `PlaybackBookmark` modeli ve `flet-audio` altyapısı hazırdır.
- **Taranmış PDF için ücretsiz OCR:** `ParserRegistry` üzerinden eklenebilir.

## Bulutta Otomatik APK Derleme

`.github/workflows/build-apk.yml` iş akışı `main` dalına her push işleminde veya **Actions → Run workflow** ile ücretsiz olarak `sesli_kitap.apk` derleyip hem **Artifacts** hem de **Releases** altında yayınlar.
