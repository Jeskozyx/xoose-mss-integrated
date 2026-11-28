# Xoose Builder Engine

Python Build Engine yang menghubungkan Laravel Xoose dengan template aplikasi LoveYou berbasis Windows executable (`.exe`) menggunakan PyInstaller (`onefile` dan `onedir`) dengan persistent cache, file locking per cache key, dan managed `.spec` deterministik.

## Struktur Paket
- `src/xoose_builder/`:
  - `cli.py`: Antarmuka CLI (`validate`, `workspace`, `build`, `sign`, `bundle-browser-capture`)
  - `cache.py`: `BuildCacheManager`, perhitungan `cache_key` deterministik & `dependency_fingerprint`, deteksi `cache_hit`/`miss`/`bypassed`, serta exclusive cross-process file lock (`CacheLock`)
  - `spec_generator.py`: Generator `.spec` deterministik dan terkelola (`onefile` & `onedir`, `upx=False`, write-if-changed, dependency & binary/data filtering berbasis bukti)
  - `builder.py`: Orkestrator PyInstaller (`BuildEngine`), sanitasi `PATH` Windows, redaksi secret pada log, dan parser telemetry durasi per tahap
  - `manifest.py`: Validasi schema manifest JSON (termasuk `build.clean_build`) & guard anti-kebocoran secret
  - `workspace.py`: Pengelolaan salinan kerja proyek terisolasi dengan sinkronisasi in-place & *write-if-changed* untuk menjaga stabilitas `mtime` dan custom `.ico`
  - `browser_bundle.py`: Bundler Browser Extension (Chromium & Firefox) + Native Messaging Host (`PyInstaller --onedir`) + Windows Registry Installer
  - `signer.py`: Perhitungan checksum SHA-256 & signature HMAC-SHA256
  - `exceptions.py`: Definisi exception keamanan dan runtime
- `tests/`: Unit & integration tests (`test_build_cache.py`, `test_custom_icon_pipeline.py`, `test_builder_m6_integration.py`, `test_cli.py`, `test_workspace.py`, `test_manifest_schema.py`, `test_validation.py`, `test_browser_capture_bundle.py`).

## Struktur Direktori Terpisah
Engine memisahkan cache, spec, output artefak, dan log agar artefak build pengguna tidak pernah terhapus otomatis sekaligus memaksimalkan reuse `Analysis-00.toc` / `PYZ-00.toc`:
- **Persistent Cache**: `D:/KULIAH/KODINGAN/xoose-loveyou/cache/`
  - `<cache_key>/work/`: PyInstaller `--workpath` persisten (tidak terikat `build_id`)
  - `<cache_key>/meta.json`: Metadata cache (`dependency_fingerprint`, `hit_count`, `valid`, versi Python & PyInstaller)
  - `<cache_key>.lock`: Exclusive OS file lock per cache key untuk mencegah korupsi cache pada build konkuren
- **Managed Spec**: `D:/KULIAH/KODINGAN/xoose-loveyou/specs/<slug>_<format>.spec` (hanya ditulis ulang jika hash konten berubah)
- **Output Artefak**: `D:/KULIAH/KODINGAN/xoose-loveyou/builds/<slug>/build_<id>/dist/` (dipertahankan utuh untuk download Laravel & riwayat artefak)
- **Log Build**: `D:/KULIAH/KODINGAN/xoose-loveyou/logs/<slug>_build_<id>.log`

## Cara Penggunaan CLI
```powershell
# Validasi manifest
python -m xoose_builder.cli validate --manifest "path/to/manifest.json"

# Sinkronisasi workspace proyek (in-place, menjaga mtime file tak berubah & custom .ico)
python -m xoose_builder.cli workspace --manifest "path/to/manifest.json" --workspace-root "D:/KULIAH/KODINGAN/xoose-loveyou/workspace" --force

# Build normal (memanfaatkan persistent cache & managed .spec; mendukung onefile dan onedir)
python -m xoose_builder.cli build `
  --manifest "path/to/manifest.json" `
  --workspace-root "D:/KULIAH/KODINGAN/xoose-loveyou/workspace" `
  --output-dir "D:/KULIAH/KODINGAN/xoose-loveyou/builds" `
  --logs-dir "D:/KULIAH/KODINGAN/xoose-loveyou/logs" `
  --cache-dir "D:/KULIAH/KODINGAN/xoose-loveyou/cache" `
  --spec-dir "D:/KULIAH/KODINGAN/xoose-loveyou/specs" `
  --build-id "42" `
  --format onefile

# Clean build eksplisit (hanya membersihkan workpath milik cache key terkait & meneruskan --clean ke PyInstaller)
python -m xoose_builder.cli build --manifest "path/to/manifest.json" --format onefile --clean-build

# Bundle Browser Extension + Native Messaging Host (PyInstaller onedir)
python -m xoose_builder.cli bundle-browser-capture --bundle-id v1
```

## Flag Baru Subcommand `build`
- `--clean-build`: Bersihkan direktori `work` milik `cache_key` saat ini (di bawah lock) lalu jalankan PyInstaller dengan `--clean`. Tidak pernah menghapus cache key lain maupun artefak di `builds/`.
- `--cache-dir <path>`: Direktori persistent cache PyInstaller (default `D:/KULIAH/KODINGAN/xoose-loveyou/cache`).
- `--spec-dir <path>`: Direktori managed `.spec` PyInstaller (default `D:/KULIAH/KODINGAN/xoose-loveyou/specs`).

## Menjalankan Laravel Asynchronous Queue Worker
Jalur build normal dari Dashboard Laravel Xoose menggunakan antrean asynchronous (`builds`) agar request browser tidak terblokir. Jalankan worker di direktori Laravel (`D:\laragon\www\xoose`):
```powershell
php artisan queue:work --queue=builds,default --tries=1 --timeout=3600
```

## Pengujian
```powershell
cd D:\KULIAH\KODINGAN\xoose-loveyou\builder
pytest -v
```
