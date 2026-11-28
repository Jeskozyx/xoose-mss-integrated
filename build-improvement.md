# TASK: OPTIMASI PYINSTALLER BUILD ENGINE XOOSE–LOVEYOU

Kamu bertindak sebagai Senior Python Build Engineer dan Laravel Engineer.

## Lokasi proyek

- Integrasi: `D:\KULIAH\KODINGAN\xoose-loveyou`
- Laravel Xoose: `D:\laragon\www\xoose`
- LoveYou source: `D:\KULIAH\KODINGAN\screenshotusingpy`

Repository:
- https://github.com/Jeskozyx/xoose-mss-integrated
- https://github.com/Jeskozyx/xoose-
- https://github.com/Jeskozyx/loveyou-mss

## Tujuan

Mempercepat proses build aplikasi LoveYou, terutama format PyInstaller ONEFILE, tanpa mengurangi fitur, merusak dependency, atau mengubah arsitektur utama Xoose–LoveYou.

## Tahap 0 — Audit

Periksa:
- `builder/src/xoose_builder/builder.py`
- `builder/src/xoose_builder/cli.py`
- `builder/src/xoose_builder/manifest.py`
- `builder/README.md`
- `app/Services/BuildService.php`
- `app/Jobs/BuildApplicationJob.php`
- `app/Http/Controllers/AppBuildController.php`
- `backend/compile.bat`
- `backend/screenshot_service.py`
- semua dependency dan konfigurasi PyInstaller.

Catat waktu setiap tahap build:
1. Workspace preparation.
2. PyInstaller Analysis.
3. Dependency collection.
4. PYZ archive.
5. EXE assembly.
6. Final artifact generation.

Jangan mengubah kode sebelum laporan audit selesai.

## Tahap 1 — Optimasi cache PyInstaller

Implementasikan setelah persetujuan audit:

1. Hilangkan `--clean` dari build normal.
2. Tambahkan opsi `clean_build` yang hanya aktif jika admin secara eksplisit memilih clean build.
3. Gunakan persistent workpath berdasarkan project slug, format build, versi Python, versi PyInstaller, dan fingerprint dependency.
4. Jangan membuat cache workpath baru berdasarkan build ID.
5. Pisahkan folder cache, output, spec, dan log.
6. Pastikan cache tidak digunakan secara bersamaan oleh dua proses build yang dapat saling merusak. Gunakan lock per cache key.
7. Sediakan mekanisme invalidasi cache jika dependency atau konfigurasi build berubah.

Jangan menghapus output build lama secara otomatis.

## Tahap 2 — Optimasi dependency collection

Audit semua:
- hidden imports;
- `--collect-all`;
- DLL;
- package metadata;
- data files;
- PyInstaller hooks.

Periksa kebutuhan aktual `webview`, `pythonnet`, `PIL`, MSS, Supabase, HTTPX, Pydantic, pystray, dan seluruh modul LoveYou.

Kurangi dependency collection yang tidak dibutuhkan, tetapi jangan menghapus dependency hanya berdasarkan dugaan.

Pastikan aplikasi tetap dapat:
- membuka UI PyWebView;
- menjalankan system tray;
- mengambil screenshot MSS;
- mengubah format gambar;
- terhubung ke Supabase;
- menjalankan Agent;
- menjalankan Browser Capture jika fitur tersebut tersedia;
- melakukan auto-start sesuai konfigurasi.

## Tahap 3 — Optimasi SPEC

Evaluasi penggunaan `.spec` file yang stabil dan terkelola.

Buat konfigurasi build ONEFILE dan ONEDIR yang konsisten.

Jangan membuat spec baru secara acak setiap build. Pertahankan cache Analysis selama input dan dependency tidak berubah.

Pastikan konfigurasi data files, icon, hidden imports, runtime hooks, dan binary tetap benar.

## Tahap 4 — Laravel asynchronous build

Periksa checkbox `Jalankan Langsung (Sync)`.

Pertahankan mode sync sebagai opsi khusus jika memang dibutuhkan, tetapi jadikan asynchronous queue sebagai jalur normal.

Gunakan:
- Laravel database queue yang sudah tersedia;
- `BuildApplicationJob`;
- `BuildService`;
- Build Monitor dan status polling yang sudah ada.

Pastikan proses build tidak berjalan dalam request browser ketika asynchronous dipilih.

Dokumentasikan perintah worker:
`php artisan queue:work`

Jangan mengubah sistem queue yang sudah berjalan tanpa memeriksa konfigurasi aktual.

## Tahap 5 — Pengujian dan benchmarking

Lakukan benchmark pada konfigurasi yang sama:

A. Build ONEFILE sebelum optimasi.
B. Build ONEFILE setelah optimasi.
C. Build ONEDIR setelah optimasi.
D. Build ulang tanpa perubahan source.
E. Build setelah dependency berubah.

Catat:
- waktu total;
- waktu Analysis;
- waktu dependency collection;
- waktu packaging;
- ukuran EXE;
- penggunaan CPU dan RAM;
- keberhasilan menjalankan aplikasi.

Gunakan median dari beberapa percobaan, bukan satu hasil saja.

Uji seluruh fitur LoveYou setelah build.

## Tahap 6 — Dashboard

Jika memungkinkan, tambahkan informasi:
- Build mode.
- Cache hit/miss.
- Clean build aktif/tidak.
- Analysis duration.
- Packaging duration.
- Total duration.
- Ukuran artifact.
- Build status.

Jangan menampilkan klaim peningkatan performa jika belum dibuktikan dengan benchmark.

## Aturan wajib

- Jangan mengganti PyInstaller dengan Nuitka atau framework lain sebelum ada hasil benchmark dan persetujuan.
- Jangan menghapus dependency tanpa pengujian.
- Jangan mengubah source template LoveYou secara langsung.
- Jangan menghapus cache atau artifact pengguna secara otomatis.
- Jangan menimpa perubahan Git yang belum di-commit.
- Pertahankan dukungan ONEFILE dan ONEDIR.
- Jangan mengubah fitur aplikasi hanya demi memperkecil ukuran EXE.

## Hasil yang harus diberikan

Buat:
1. `docs/build-performance-audit.md`
2. `docs/build-performance-benchmark.md`
3. Daftar file yang perlu diubah.
4. Rencana implementasi setiap tahap.
5. Hasil benchmark sebelum dan sesudah optimasi.
6. Instruksi menjalankan build dan queue worker.

Mulai hanya dari Tahap 0. Audit terlebih dahulu dan tunggu persetujuan sebelum mengubah kode.