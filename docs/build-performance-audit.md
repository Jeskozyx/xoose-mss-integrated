# Laporan Audit Performa PyInstaller Build Engine Xoose–LoveYou (Tahap 0)

> **Status Dokumen**: Selesai — Menunggu persetujuan pengguna sebelum implementasi Tahap 1 s/d Tahap 6.  
> **Cakupan Tahap 0**: Audit read-only menyeluruh terhadap build engine Python (`xoose-loveyou`), pipeline & queue Laravel (`xoose`), source template LoveYou (`screenshotusingpy`), serta benchmark baseline PyInstaller `ONEFILE` sebelum optimasi (3 percobaan + median). **Tidak ada satu pun file kode aplikasi yang diubah pada Tahap 0.**

---

## 1. Ringkasan Eksekutif & Temuan Bottleneck Utama

Berdasarkan pengukuran empiris **3 percobaan independen** terhadap pipeline aktual `xoose-builder` (`workspace --force` + `build --format onefile`) dengan konfigurasi default LoveYou:

- **Median waktu total build ONEFILE saat ini**: **`43,636 detik`** (Run 1: `43,636 s`, Run 2: `42,489 s`, Run 3: `45,810 s`). Sebagai pembanding beban produksi nyata di mesin yang sama, riwayat build Sync pada database SQLite Laravel (`app_builds`) mencatat durasi **`58 detik`** (`#32`, log PyInstaller `57,00 s`), **`94 detik`** (`#28`), hingga **`182 detik`** (`#30`).
- **Ukuran artefak ONEFILE `.exe`**: **`33,935 MB`** (`35.583.567 bytes`, median 3 percobaan).
- **Konsumsi resource proses build**: Peak RAM tree **`261,09 MB`** RSS (proses utama PyInstaller `220,38 MB`), Total CPU time **`37,578 s`** (rerata `86,63%` 1-core / `21,66%` sistem 4-thread, spawning `37` proses per build).
- **Distribusi waktu paling dominan**: **Tahap 2 (PyInstaller Analysis `26,381 s` / `60,5%`) + Tahap 3 (Dependency Collection `11,754 s` / `26,9%`) menghabiskan median `38,967 detik` atau `89,3%` dari total waktu build.** Sebaliknya, fase pengemasan murni relatif cepat: `PYZ archive` hanya **`0,831 s` (`1,9%`)**, `EXE assembly` (PKG + EXE) **`2,972 s` (`6,8%`)**, `Workspace preparation` **`0,253 s` (`0,6%`)**, dan `Final artifact generation` **`0,679 s` (`1,6%`)**.

### Lima Bottleneck Utama yang Terbukti Secara Empiris

1. **`--clean` dipaksa aktif di setiap build (`builder.py:88`, `browser_bundle.py:151`)**  
   Setiap eksekusi build menghapus folder `work/` dan mengosongkan cache global PyInstaller (`C:\Users\Jeskozyx\AppData\Local\pyinstaller`), memaksa PyInstaller membangun ulang seluruh graf modul dari nol.
2. **`workpath` dan `specpath` terikat ke `build_{id}` (`builder.py:190-193`) — 0% Cache Reuse**  
   Folder kerja diletakkan di `builds/<slug>/build_<id>/work/`. Akibatnya `Analysis-00.toc`, `PYZ-00.toc`, dan `base_library.zip` tidak pernah digunakan kembali antar-build, fase `~38,97 s` selalu berulang penuh, dan folder `builds/` telah menumpuk **`>1,4 GB`** sisa `work/` (`~50,82 MB` per build) di 17 folder proyek. Selain itu belum ada mekanisme lock file untuk mencegah race condition jika cache dibuat persisten.
3. **Regenerasi `.spec` dari 50+ argumen CLI + 3x `--collect-all` (`PIL`, `webview`, `pythonnet`) yang over-broad (`builder.py:81-182`)**  
   - Menjalankan `collect_all()` berulang sebelum Analysis memakan **`2,354 s`** + memproses `61` hidden imports (**`2,841 s`**, 55 di antaranya `PIL.*`).
   - Ketiga paket tersebut sebenarnya **sudah memiliki hook resmi PyInstaller** yang berjalan otomatis (`hook-PIL*.py`, `webview/__pyinstaller/hook-webview.py`, `pythonnet/_pyinstaller/hook-clr.py`, `contrib/hook-clr_loader.py`).
   - Penggunaan `--collect-all` menduplikasi **142+ file `.py` mentah sebagai DATA** (sudah ada sebagai bytecode di `PYZ.pyz`), menyertakan `PIL/_avif.cp314-win_amd64.pyd` (**`4,12 MB` terkompresi / `7,52 MB` mentah** — AVIF tidak digunakan), `pywebview-android.jar`, `Python.Runtime.xml` (`184,8 KB`), DLL arsitektur `win-arm64`/`win-x86`, serta ikut menarik modul **`PyInstaller`, `pefile`, dan `win32ctypes`** ke dalam EXE aplikasi pengguna!
4. **Bloat dependency transitif & `--hidden-import` tidak terpakai (terverifikasi via `Analysis-00.toc` & `xref`)**  
   - `pygments` (`340` modul) + `rich` (`94` modul) + `click` (`16` modul) = **`455` entri (`2,77 MB` terkompresi / `6,24 MB` mentah)** dan **`~3,41 s`** waktu hook (`hook-rich.py` `2,018 s` + `hook-pygments.py` `1,388 s`), seluruhnya tertarik secara transitif hanya oleh `httpx._main` (CLI `python -m httpx`) dan helper debug opsional Pydantic.
   - `--hidden-import=requests` (`builder.py:140`) memiliki **0 import** di seluruh kode LoveYou maupun seluruh dependency-nya, namun menarik `requests` + `urllib3` + `charset_normalizer` (`~0,45 MB` terkompresi / `1,12 MB` mentah, `~1,22 s` Analysis).
   - Kandidat evaluasi hati-hati (wajib uji runtime di Tahap 2): `setuptools` (`158` entri, `1,004 MB` terkompresi, `~4,33 s` Analysis), `PIL._imagingft` (`0,98 MB` terkompresi / `2,14 MB` mentah), serta temuan anomali **39 DLL UCRT/`api-ms-win-*` (`1,25 MB` terkompresi / `2,62 MB` mentah)** yang tertarik dari `D:\Program Files\Netease\MuMuPlayer\nx_main\` pada environment `PATH`.
5. **Cacat Kritis Laravel Asynchronous Queue & Live Build Monitor (`D:\laragon\www\xoose`)**  
   - Tidak ada worker `php artisan queue:work` yang aktif berjalan sehingga **`32` baris job tertumpuk** di tabel `jobs` (`3` build aktif macet di `status='queued'`, `8` orphan `BuildApplicationJob`, `21` `IngestAgentLogsJob`).
   - **`DB_QUEUE_RETRY_AFTER` default `90 detik` < `BuildApplicationJob::$timeout` (`3600 detik`)** (`config/queue.php:43` vs `BuildApplicationJob.php:14`): karena build aktual sudah mencapai `94–182 detik`, menjalankan worker dengan konfigurasi sekarang berisiko **menduplikasi eksekusi build secara paralel** atau memicu `MaxAttemptsExceededException`.
   - `BuildApplicationJob` belum memiliki `$tries = 1`, `$maxExceptions = 1`, `$deleteWhenMissingModels = true`, maupun handler `failed(\Throwable $e)`.
   - **Live Log Streaming mati selama build berjalan** karena `BuildService::executeBuild()` baru menyimpan `log_path` ke database *setelah* `$process->run()` selesai, dan **polling JS Build Monitor (`show.blade.php:419`) mati pada mode async** karena hanya dirender ketika `status === 'building'` (mengabaikan `queued` dan `preparing`).

> **Catatan Kejujuran Metrik**: Laporan Tahap 0 ini hanya menyajikan angka aktual hasil audit dan benchmark baseline. Tidak ada klaim persentase percepatan atau pengurangan ukuran EXE yang bersifat spekulatif; seluruh hasil sesudah optimasi akan diukur secara objektif pada **Tahap 5** (`docs/build-performance-benchmark.md`).

---

## 2. Lingkungan & Lokasi Proyek Aktual

### 2.1 Lokasi Repository & Status Git Awal

| Komponen | Lokasi Lokal | Repository GitHub | Perubahan Lokal Belum Di-commit (Wajib Dijaga) |
|---|---|---|---|
| **Integrasi & Build Engine** | `D:\KULIAH\KODINGAN\xoose-loveyou` | `Jeskozyx/xoose-mss-integrated` | `M builder.py`, `M manifest.py`, `M workspace.py`, `?? build-improvement.md`, `?? builder/tests/test_custom_icon_pipeline.py` (custom icon pipeline) |
| **Laravel Xoose Dashboard** | `D:\laragon\www\xoose` | `Jeskozyx/xoose-` | `31` file modified + `6` untracked (UI redesign, LiveSync, custom icon) |
| **LoveYou Source Template** | `D:\KULIAH\KODINGAN\screenshotusingpy` | `Jeskozyx/loveyou-mss` | `M backend/screenshot_service.py`, `M loveyou.exe`, `M tests/test_services_m1.py`, `?? tests/test_custom_tray_icon.py` |

### 2.2 Spesifikasi Lingkungan Runtime & Toolchain (Terverifikasi Read-Only)

- **Perangkat Keras & OS**: Intel Core i3-1115G4 @ 3.00 GHz (2 Core / 4 Thread), RAM `7,71 GB`, Windows 11 (`10.0.26300-SP0`, AMD64).
- **Python Build Stack**:
  - Python: `3.14.10` (`C:\Users\Jeskozyx\AppData\Local\Programs\Python\Python314\python.exe`, 64-bit).
  - PyInstaller: `6.22.3` | `pyinstaller-hooks-contrib`: `2026.10` | `altgraph`: `0.17.5` | `pefile`: `2024.8.26` | `pywin32-ctypes`: `0.2.3`.
  - UPX: **Tidak terpasang** (`where.exe upx` tidak ditemukan), namun `.spec` hasil generate PyInstaller tetap menyetel `upx=True` (`loveyou.spec:38`, `tempik-kuda.spec:297`).
  - Paket inti terpasang: `pywebview==6.2.1`, `pythonnet==3.2.1`, `clr-loader==0.3.1`, `pillow==13.0.0`, `mss==10.2.0`, `pystray==0.19.5`, `supabase==2.34.1` (`supabase-auth`, `postgrest`, `realtime`, `storage3`, `supabase-functions` semua `2.34.1`; paket lama `gotrue` tidak ada), `httpx==0.28.1`, `httpcore==1.0.9`, `anyio==4.16.0`, `certifi==2026.10.23`, `requests==2.34.2`, `pydantic==2.14.3`, `pydantic-core==2.50.4`, `websockets==15.0.1`, `cryptography==50.0.2`, `PyJWT==2.15.1`, `cffi==2.1.1`, `bottle==0.13.4`, `proxy-tools==0.1.0`, `xoose-builder==0.1.0`.
- **Laravel & PHP Stack**:
  - PHP: `8.5.9` (ZTS x64, `max_execution_time=36000`, `memory_limit=512M`).
  - Framework: Laravel `13.43.0`.
  - Database & Queue: `DB_CONNECTION=sqlite`, `QUEUE_CONNECTION=database`.
  - Konfigurasi `.env` non-rahasia aktif: `APP_BUILDER_TEMPLATE_PATH`, `APP_BUILDER_ENGINE_PATH`, `APP_BUILDER_WORKSPACE_PATH`, `APP_BUILDER_OUTPUT_PATH`, `APP_BUILDER_LOG_PATH`, `APP_BUILDER_TEMP_PATH` (mengarah ke `xoose-loveyou/*` dan `screenshotusingpy`), `APP_BUILDER_PYTHON="python"`, `APP_BUILDER_TIMEOUT=3600`. Belum ada `DB_QUEUE_RETRY_AFTER`, `APP_BUILDER_CACHE_PATH`, maupun `APP_BUILDER_SPEC_PATH`.

---

## 3. Audit Python Build Engine & Dependency

### 3.1 Audit File Sumber & Cacat Arsitektur Build Engine

| File | Temuan Konkret (Baris Kode) | Dampak Terhadap Performa / Keandalan |
|---|---|---|
| `builder/src/xoose_builder/builder.py` | **L88**: menyisipkan `"--clean"` tanpa syarat pada semua build. | Menghapus `work/` + mengosongkan global cache PyInstaller tiap kali build. |
| `builder/src/xoose_builder/builder.py` | **L190-193**: `work_dir = target_build_dir / "work"`, `spec_dir = target_build_dir` (di dalam `builds/<slug>/build_<id>/`). | 0% reuse `Analysis-00.toc`/`PYZ-00.toc`, menumpuk `~50,82 MB` cache mati per build (`>1,4 GB` di `builds/`). |
| `builder/src/xoose_builder/builder.py` | **L81-182**: memanggil `python -m PyInstaller` dengan 50+ flag CLI ke `screenshot_service.py` (termasuk 3 `--collect-all` di L171-173 & `--hidden-import=requests` di L140). | Menimpa/membuat `.spec` baru tiap build, menjalankan `collect_all()` ulang (`2,354 s`), dan tidak menggunakan `.spec` persisten. |
| `builder/src/xoose_builder/builder.py` | **L89-90** + **L143-167**: `--paths=<ws>` dan `--paths=<ws>/backend` ditambah hidden import `schemas.*`, `services.*`, `agent.*`, sementara `screenshot_service.py:45-74` memakai `try: from backend.X except ImportError: from X`. | Modul internal LoveYou teranalisis ganda di `xref` (`backend.agent.*` & `agent.*`). Evaluasi penyederhanaan `--paths` di Tahap 2 tanpa mengubah template LoveYou. |
| `builder/src/xoose_builder/builder.py` | Ketiadaan mekanisme lock cache konkuren & parsing durasi per tahap ke JSON output. | Berisiko korup (`PermissionError` Windows / rusak TOC) bila `workpath` dibuat persisten tanpa file lock per cache key; belum menyediakan metrik Tahap 6. |
| `builder/src/xoose_builder/browser_bundle.py` | **L151** (`"--clean"`) & **L160** (`"--collect-all=PIL"`). | Native Messaging Host (`xoose-native-host`, `--onedir --console`) juga terdampak `--clean` dan bloat `--collect-all=PIL`. |
| `builder/src/xoose_builder/cli.py` | **L183-191**: subcommand `build` hanya menerima `--manifest`, `--workspace-root`, `--output-dir`, `--logs-dir`, `--build-id`, `--format`. | Belum mendukung `--clean-build`, `--cache-dir`, maupun `--spec-dir`. |
| `builder/src/xoose_builder/manifest.py` | **L173-204**: dataclass `BuildConfig` hanya memuat `format` & `clean_workspace` (belum ada `clean_build`). | Belum dapat membawa flag opsional `clean_build` dari manifest bila diperlukan. |
| `builder/src/xoose_builder/workspace.py` | **L394, L432, L450**: `_apply_configuration()` selalu menulis ulang `backend/config.ini`, `invite.html`, `yes.html` walaupun isinya identik. | Mengubah `mtime` file data pada setiap prepare workspace sehingga dapat memicu rebuild PKG/EXE yang tidak perlu pada warm cache (perlu *write-if-changed*). |
| `builder/README.md` | Dokumentasi masih menggambarkan layout lama `builds/<slug>/build_<id>/work`. | Perlu diperbarui di Tahap 3 untuk mendokumentasikan persistent cache, `--clean-build`, managed `.spec`, dan lock cache. |
| `screenshotusingpy/backend/compile.bat` & `loveyou.spec` | Skrip manual lokal menghapus `build/`, `dist/`, `loveyou.spec` dan memakai `--collect-all webview` + `--collect-all pythonnet`, `upx=True`. | **Catatan Aturan Wajib**: Hanya dicatat sebagai referensi audit; **tidak diubah** karena termasuk source template LoveYou. |

### 3.2 Audit `--collect-all` vs PyInstaller Hooks Resmi

Ringkasan `Analysis-00.toc` aktual (`tempik-kuda_build_32` & benchmark Run 1): `1.835–1.836` `PYMODULE` (`24,72–29,70 MB` uncomp), `91` `BINARY/EXTENSION` (`48,49 MB` uncomp), dan `241–242` `DATA` (`3,88–3,89 MB` uncomp).

| Flag di `builder.py` | Ukuran Aktual & Dampak `collect_all()` | Hook Resmi yang Sudah Otomatis Berjalan | Klasifikasi & Bukti Bloat |
|---|---|---|---|
| `--collect-all=PIL` (`builder.py:173`, `browser_bundle.py:160`) | **14,06 MB** di disk (`114` file; `.pyd` `13,21 MB`). Di EXE: **`7,427 MB` comp / `15,734 MB` uncomp** (`21,89%` EXE!). Menambah `97–107` file `.py`/`.pyi` mentah sebagai DATA (`1,18 MB` uncomp) + `55` hidden imports `PIL.*`. | `hook-PIL.py`, `hook-PIL.Image.py`, `hook-PIL.ImageFilter.py`, `hook-PIL.SpiderImagePlugin.py` | **OVER-BROAD (Bloat #1)**. Menarik `PIL/_avif.cp314-win_amd64.pyd` (**`4,12 MB` comp / `7,52 MB` uncomp** — AVIF tidak dipakai), `PIL/_imagingft.pyd` (**`0,98 MB` comp / `2,14 MB` uncomp**), `PIL/_imagingcms` (`266 KB`), `_imagingmath`/`_imagingmorph`/`_imagingtk`, 40+ plugin format eksotis, dan duplikasi file `.py` sebagai DATA. *Catatan*: `hook-PIL.Image.py` sendiri juga menarik `PIL.AvifImagePlugin` kecuali dikecualikan secara terkendali di Tahap 2. |
| `--collect-all=webview` (`builder.py:171`) | **1,53 MB** di disk (`60` file). Di EXE: **`0,737 MB` comp / `2,151 MB` uncomp** (`113` entri termasuk `45` `.py` DATA). | Entry-point resmi `pyinstaller40`: `webview/__pyinstaller/hook-webview.py` (mengambil `webview/lib`, `webview/js`, DLL WebView2). | **OVER-BROAD & BUGGY**. (1) Menyertakan `webview.__pyinstaller.hook-webview` sebagai hiddenimport yang ikut menarik **`PyInstaller` (23 modul, `0,37 MB`) + `pefile` (`0,29 MB`) + `win32ctypes`** ke dalam EXE user (`~1,94 s` Analysis!), (2) menyalin `pywebview-android.jar` + 15 modul Android (memicu warning gagal koleksi), (3) menarik platform non-Windows (`cocoa`, `gtk`, `qt`, `cef`, `mshtml`), (4) menduplikasi `.py` sebagai DATA, dan (5) membawa `WebView2Loader.dll` untuk `win-arm64` & `win-x86` pada build 64-bit. |
| `--collect-all=pythonnet` (`builder.py:172`) | **0,62 MB** di disk (`6` file). `pythonnet + clr_loader` di EXE: **`0,280 MB` comp**. | Entry-point resmi `pyinstaller40`: `pythonnet/_pyinstaller/hook-clr.py` (`Python.Runtime.dll`, `deps.json`) + `contrib/hook-clr_loader.py` (`clr_loader/ffi/dlls`). | **OVER-BROAD**. Menduplikasi `hook-clr.py`, menarik `pythonnet._pyinstaller.hook-clr` ke hiddenimports (ikut menarik `PyInstaller`), dan menyertakan dokumentasi XML IntelliSense `Python.Runtime.xml` (`184,8 KB` uncomp). |

### 3.3 Klasifikasi `--hidden-import` & Bloat Transitif (`builder.py:126-167`)

| Kategori | Modul / Paket | Bukti Audit (AST Import / XRef / Hook) & Rencana Penanganan Tahap 2 |
|---|---|---|
| **ESSENTIAL** *(Wajib dipertahankan)* | `webview`, `webview.platforms.winforms`, `webview.platforms.edgechromium`, `webview.platforms.win32`, `clr` | Dipakai `webview.start(gui="edgechromium")` (`screenshot_service.py:34,1797`). Saat melepas `--collect-all=webview`, pastikan ketiga submodule Windows tetap terdaftar eksplisit. |
| **ESSENTIAL** | `pystray._win32` | Backend tray Windows (`screenshot_service.py:33,1518`). `contrib/hook-pystray.py` menarik backend `_darwin`/`_xorg`/`_gtk` yang dapat dievaluasi exclude di Tahap 2. |
| **ESSENTIAL** | `mss`, `mss.windows` | Capture layar Windows (`screenshot_service.py:30-31,871`). `mss.darwin`/`mss.linux` sudah di-exclude di `builder.py:176-177`. |
| **ESSENTIAL** | `PIL`, `PIL._webp` (+ eksplisit `PIL.Image`, `PIL.ImageDraw`, `WebP/Jpeg/Png/Ico/BmpImagePlugin`) | Dipakai konversi WebP/JPEG/PNG & icon tray/fallback (`screenshot_service.py:32,879-897,1047-1075`). |
| **ESSENTIAL** | `supabase` (+ `supabase_auth`, `postgrest`, `storage3`, `realtime`, `supabase_functions`), `httpx`, `httpcore`, `anyio`, `certifi`, `pydantic`, `pydantic_core`, `cryptography`, `websockets` | Terbukti dipakai oleh `screenshot_service.py:35,911`, `agent/api_client.py:10`, dan `schemas/service_schemas.py:11`. `supabase_auth` → `jwt` → `cryptography`, `realtime` → `websockets`, TLS → `certifi/cacert.pem` (`230 KB`). **Dilarang dihapus berdasarkan dugaan.** |
| **ESSENTIAL** | Modul internal LoveYou: `schemas.*`, `services.*` (11 modul), `agent.*` (10 modul) | Wajib karena pola fallback `try: from backend.X except ImportError: from X` (`screenshot_service.py:45-74`). |
| **POTENTIALLY UNUSED** *(Kandidat hapus teruji)* | `--hidden-import=requests` (`builder.py:140`) | **0 kemunculan** di seluruh `screenshotusingpy/backend`, `native-host`, maupun seluruh dependency runtime. Menarik `requests` + `urllib3` + `charset_normalizer` (`~0,45 MB` comp / `1,12 MB` uncomp, `~1,22 s` Analysis). Uji penghapusan penuh di Tahap 2. |
| **BLOAT TRANSITIF** *(Kandidat exclude teruji)* | `pygments` (`340` mod), `rich` (`94` mod), `click` (`16` mod), `httpx._main` | Total **`455` entri (`2,77 MB` comp / `6,24 MB` uncomp)** + **`~3,41 s`** waktu hook (`hook-rich.py` `2,018 s` + `hook-pygments.py` `1,388 s`). Hanya ditarik CLI `httpx._main` & pretty-print debug opsional Pydantic. Uji eksklusi + verifikasi `httpx`/`pydantic`/`supabase` di Tahap 2. |
| **EVALUASI HATI-HATI** *(Wajib uji menyeluruh)* | `PIL._avif` (`4,12 MB` comp), `PIL._imagingft` (`0,98 MB` comp), `PIL._imagingcms`, `PIL.ImageTk`/`ImageQt`; `setuptools` (`158` entri, `1,004 MB` comp, `~4,33 s`); 39 DLL UCRT/`api-ms-win-*` dari `MuMuPlayer` di `PATH` (`1,25 MB` comp) | `PIL.ImageDraw` di LoveYou hanya memanggil `polygon`/`pieslice`/`ellipse` tanpa font, namun wajib diuji apakah `ImageDraw` mengimpor `ImageFont` secara lazy atau top-level. `setuptools` ditarik `cffi._shimmed_dist_utils` (compile-time CFFI, bukan `ffi.dlopen()`), namun wajib diuji dengan `clr_loader`, `webview`, dan `cryptography`. DLL UCRT dari `MuMuPlayer` perlu diuji pembersihannya via sanitasi `PATH` / filter binary di Windows 10/11 target. |

### 3.4 Verifikasi Kebutuhan Runtime 8 Fitur Wajib LoveYou

| # | Fitur Wajib LoveYou | Kebutuhan Runtime Terverifikasi |
|---|---|---|
| 1 | **PyWebView UI** | `webview` (`winforms`, `edgechromium`, `win32`), `pythonnet` (`Python.Runtime.dll`, `deps.json`), `clr_loader` (`ffi/dlls`, `cffi`), `bottle`, `proxy_tools`, `webview/js/*.js`, WebView2 DLL (`Core`, `WinForms`, `win-x64/native/WebView2Loader.dll`), `frontend/src/*`. |
| 2 | **System Tray (`pystray`)** | `pystray._win32`, `pystray._util.win32`, `six`, `PIL.Image`/`IcoImagePlugin`/`ImageDraw`, `resources/*.ico` (termasuk custom icon). |
| 3 | **MSS Screenshot** | `mss`, `mss.windows`, `mss.tools` (`ctypes` Win32 GDI; `mss.darwin`/`mss.linux` aman di-exclude). |
| 4 | **Konversi Format Gambar (`PIL`)** | `PIL._imaging`, `PIL._webp`, `WebPImagePlugin`, `JpegImagePlugin`, `PngImagePlugin`, `IcoImagePlugin`, `BmpImagePlugin`, `ImageDraw`. |
| 5 | **Koneksi Supabase** | `supabase`, `postgrest`, `storage3`, `supabase_auth`, `realtime`, `supabase_functions`, `httpx`, `httpcore`, `h11`, `h2`, `anyio`, `idna`, `certifi/cacert.pem`, `pydantic`, `pydantic_core`, `yarl`, `multidict`, `jwt`, `cryptography`, `websockets`. |
| 6 | **Agent** | `agent.*`, `httpx`, `certifi`, `pydantic`, `schemas.service_schemas`, stdlib `ctypes` (Windows DPAPI), `hashlib`/`hmac`. |
| 7 | **Browser Capture** | Di EXE utama: `services.browser_capture`, `agent.native_bridge`, `schemas.service_schemas`. Di Native Host terpisah (`browser_bundle.py`, `--onedir --console`): `host.py`, `protocol.py` (`msvcrt`), `image_assembler.py` (`PIL.Image` WebP/PNG/JPEG). |
| 8 | **Windows Auto-Start** | 100% stdlib (`winreg`, `tempfile`, `subprocess` menjalankan `cscript //nologo` membuat `.lnk` di `Shell:Startup`). Nol dependency eksternal. |

### 3.5 TOP 15 Paket / Grup DLL & File Individual Terbesar di Dalam ONEFILE EXE

Hasil inspeksi langsung `CArchive` (PKG, `345` entri) dan `PYZ.pyz` (`1.835` modul) dari artefak ONEFILE Run 1 (`33,935 MB`):

#### A. TOP 15 Grup Paket / DLL / Direktori Data Terbesar

| # | Grup Paket / DLL / Data | Entri | Kompresi (MB) | % EXE | Uncompressed (MB) | Komposisi (`PKG` / `PYZ`) |
|---:|---|---:|---:|---:|---:|---|
| 1 | **PIL (Pillow)** | 219 | **7,427** | 21,89% | 15,734 | `6,77 MB` PKG (EXTENSION+DATA) + `0,65 MB` PYZ (97 mod) |
| 2 | **Python runtime & VC++/UCRT DLLs** | 43 | **3,567** | 10,51% | 8,464 | `python314.dll` + VC++ + 39 UCRT/`api-ms-win-*` |
| 3 | **cryptography** | 63 | **3,566** | 10,51% | 10,105 | `3,39 MB` PKG (`_rust.pyd`) + `0,18 MB` PYZ (53 mod) |
| 4 | **Python stdlib (PYZ bytecode)** | 253 | **2,597** | 7,65% | 6,158 | `2,60 MB` PYZ (`asyncio`, `multiprocessing`, `email`, dll.) |
| 5 | **OpenSSL DLLs (`libcrypto-3`/`libssl-3`)** | 2 | **2,451** | 7,22% | 6,991 | `2,45 MB` PKG BINARY |
| 6 | **pydantic_core** | 3 | **2,051** | 6,04% | 5,696 | `2,01 MB` PKG (`_pydantic_core.pyd`) + `0,04 MB` PYZ |
| 7 | **pygments** *(bloat dari `httpx._main`)* | 340 | **1,926** | 5,68% | 4,133 | `1,93 MB` PYZ (340 modul lexer/formatter) |
| 8 | **Python stdlib native DLLs & `.pyd`** | 20 | **1,349** | 3,98% | 2,900 | `unicodedata.pyd`, `_zstd.pyd`, `pyexpat.pyd`, `_ssl.pyd`, dll. |
| 9 | **setuptools** *(vendored + runtime hook)* | 158 | **1,004** | 2,96% | 2,365 | `0,01 MB` PKG + `1,00 MB` PYZ (150 modul) |
| 10 | **pydantic** | 112 | **0,903** | 2,66% | 2,335 | `0,03 MB` PKG (dist-info) + `0,87 MB` PYZ (106 modul) |
| 11 | **webview (`pywebview`)** | 113 | **0,737** | 2,17% | 2,151 | `0,49 MB` PKG (WebView2 DLL + 45 `.py` DATA + jar) + `0,24 MB` PYZ |
| 12 | **rich** *(bloat dari `httpx._main`)* | 94 | **0,628** | 1,85% | 1,573 | `0,63 MB` PYZ (94 modul terminal UI) |
| 13 | **Python stdlib (`base_library.zip`)** | 1 | **0,396** | 1,17% | 1,332 | `0,40 MB` PKG DATA |
| 14 | **anyio** | 43 | **0,310** | 0,91% | 0,846 | `0,31 MB` PYZ (43 modul) |
| 15 | **websockets** | 54 | **0,293** | 0,86% | 0,707 | `0,01 MB` PKG + `0,29 MB` PYZ (47 modul) |

*Posisi 16–20: `pythonnet + clr_loader` (`0,280 MB`), `urllib3` (`0,226 MB` — dari hidden-import `requests`), `click` (`0,213 MB` — bloat `httpx._main`), `charset_normalizer` (`0,188 MB` — dari `requests`), `pydoc_data` (`0,174 MB`). Sebagai pembanding, seluruh aset LoveYou sendiri sangat kecil: `resources/` hanya `43,5 KB` comp (`57,2 KB` uncomp) dan `frontend/src/` hanya `13,8 KB` comp (`43,6 KB` uncomp).*

#### B. TOP 15 File Individual Terbesar di PKG (di luar `PYZ.pyz` `12,350 MB` comp / `29,702 MB` uncomp)

1. `PIL/_avif.cp314-win_amd64.pyd` — **`4,12 MB`** comp / **`7,52 MB`** uncomp *(AVIF tidak digunakan LoveYou)*
2. `cryptography/hazmat/bindings/_rust.pyd` — **`3,37 MB`** comp / **`9,44 MB`** uncomp
3. `python314.dll` — **`2,61 MB`** comp / **`6,50 MB`** uncomp
4. `pydantic_core/_pydantic_core.cp314-win_amd64.pyd` — **`2,01 MB`** comp / **`5,51 MB`** uncomp
5. `libcrypto-3.dll` — **`1,99 MB`** comp / **`5,74 MB`** uncomp
6. `PIL/_imaging.cp314-win_amd64.pyd` — **`0,98 MB`** comp / **`2,53 MB`** uncomp
7. `PIL/_imagingft.cp314-win_amd64.pyd` — **`0,98 MB`** comp / **`2,14 MB`** uncomp
8. `libssl-3.dll` — **`0,46 MB`** comp / **`1,25 MB`** uncomp
9. `ucrtbase.dll` — **`0,43 MB`** comp / **`0,95 MB`** uncomp *(+38 `api-ms-win-*` total `0,82 MB` comp / `1,67 MB` uncomp tertarik dari `D:\Program Files\Netease\MuMuPlayer\nx_main\` di `PATH`)*
10. `base_library.zip` — **`0,40 MB`** comp / **`1,33 MB`** uncomp
11. `unicodedata.pyd` — **`0,33 MB`** comp / **`0,72 MB`** uncomp
12. `PIL/_webp.cp314-win_amd64.pyd` — **`0,20 MB`** comp / **`0,40 MB`** uncomp
13. `_zstd.pyd` — **`0,20 MB`** comp / **`0,48 MB`** uncomp
14. `pythonnet/runtime/Python.Runtime.dll` — **`0,17 MB`** comp / **`0,43 MB`** uncomp
15. `webview/lib/Microsoft.Web.WebView2.Core.dll` — **`0,13 MB`** comp / **`0,62 MB`** uncomp

---

## 4. Audit Laravel Build Pipeline & Asynchronous Queue

### 4.1 Status Operasional Queue & Database Aktual (`D:\laragon\www\xoose`)

- **Proses PHP berjalan**: hanya `php artisan serve`. **Tidak ada worker `php artisan queue:work` atau `queue:listen` yang berjalan** (skrip `php artisan dev:list` mendaftarkan `queue:listen --tries=1 --timeout=0`, namun tidak dijalankan).
- **Kondisi tabel `jobs` (`32` baris tertumpuk, `attempts=0`, `reserved_at=null`, `failed_jobs=0`)**:
  - **`11` `App\Jobs\BuildApplicationJob`**: `3` merujuk ke build aktif yang macet di `status='queued'` (`#27`, `#29`, `#31`, `format='onefile'`, `started_at=null`) + **`8` orphan job** yang merujuk ke `app_builds.id` yang sudah terhapus (`[2, 3, 18, 20, 21, 22, 24, 25]`).
  - **`21` `App\Jobs\IngestAgentLogsJob`** pada antrean `'default'` yang sama.
- **Kondisi tabel `app_builds` (`6` baris total)**: `3` `queued` (`#27`, `#29`, `#31`) dan `3` `succeeded` (`onefile`) yang dijalankan ulang via Sync karena worker tidak aktif: `#28` (`94 s`), `#30` (**`182 s`**), `#32` (`58 s`).

### 4.2 Audit Celah `BuildService.php`, `config/application-builder.php`, & Kompatibilitas Path

1. **Path `cache` & `specs` belum terpisah** (`config/application-builder.php:18-43`, `app/Services/BuildService.php:14-31`):  
   Hanya ada `template`, `engine`, `workspace`, `builds`, `logs`, `temp`.
   - *Kompatibilitas `builder:check`*: `CheckBuilderPathsCommand.php:45-74` (diuji `tests/Feature/BuilderPathCheckTest.php`) mewajibkan setiap direktori pada `config('application-builder.paths')` eksis dan writable; folder `cache` & `specs` harus dibuat/dipastikan ada agar `php artisan builder:check` tetap lulus exit code `0`.
   - *Kompatibilitas Download*: `AppBuildController::download()` (`L89-124`) memvalidasi `str_starts_with(realpath($artifactPath), realpath(config('application-builder.paths.builds')))` dan men-zip `dirname($artifactPath)` untuk `onedir`. Oleh karena itu, artefak output **tetap wajib disimpan di `builds/<slug>/build_<id>/dist/`** (sekaligus menjaga output lama tidak terhapus), sedangkan hanya `workpath` (cache) dan `specpath` yang dipindah ke folder persisten terpisah.
2. **Belum ada opsi `clean_build`, `--cache-dir`, maupun `--spec-dir`** (`BuildService.php:36-51,118-135`, `AppBuildController.php:21-38`, `ManagedAppController.php:133-163`, `show.blade.php:134-170`).
3. **BUG Live Log Streaming selama `status='building'`** (`BuildService.php:59-62,174-185,193-199` vs `AppBuildController.php:56-66`):  
   `BuildService::executeBuild()` baru mengisi `$build->log_path` di DB **setelah** `$process->run()` selesai (L184/L197). Selama build berjalan, `log_path` bernilai `null`, sehingga endpoint polling `AppBuildController::status()` selalu mengembalikan `'log' => ''` padahal Python `builder.py:271-274` sudah melakukan `log_f.flush()` baris demi baris ke `logs/{slug}_build_{id}.log`.
4. **Ketiadaan `try/catch/finally` pada `$process->run()`** (`BuildService.php:159-165`):  
   Bila terjadi `ProcessTimedOutException` atau error proses, file temp manifest (`temp/build_manifest_{slug}_{id}.json`) tertinggal dan status `app_builds`, `app_projects`, serta `managed_apps` terjebak di `'building'` secara permanen.
5. **Parsing stdout JSON & `engine_version` belum mendukung telemetry** (`BuildService.php:45,167-185`):  
   `engine_version` di-hardcode `'0.1.0'` (L45) dan `json_decode($stdout, true)` belum membaca `cache_status`, durasi per tahap, maupun `artifact_size_bytes`. (Catatan env CLI: `$_SERVER['argv']` array di PHP 8.5.9 aman di Symfony Process, namun tetap baik menyaring nilai non-skalar.)

### 4.3 Audit Celah Asynchronous Queue, `BuildApplicationJob`, & UI `show.blade.php`

1. **BUG KRITIS #1 — `DB_QUEUE_RETRY_AFTER` (`90 s`) < `BuildApplicationJob::$timeout` (`3600 s`)** (`config/queue.php:43`, `BuildApplicationJob.php:14`):  
   Karena build ONEFILE aktual sudah mencapai `94–182 s`, database queue akan melepaskan job setelah `90 s` sementara proses PyInstaller masih berjalan — memicu eksekusi duplikat paralel atau `MaxAttemptsExceededException`. Wajib menaikkan `DB_QUEUE_RETRY_AFTER >= 3720` (atau menggunakan koneksi/queue khusus `builds` dengan `retry_after >= 3720` di atas driver `database` yang sudah ada).
2. **BUG KRITIS #2 — `BuildApplicationJob` kurang pengaman produksi** (`BuildApplicationJob.php:10-30`):  
   - Belum ada `public int $tries = 1;` dan `public int $maxExceptions = 1;`.
   - Belum ada `public bool $deleteWhenMissingModels = true;` (menyalakan worker sekarang akan langsung membuat **8 orphan job** gagal `ModelNotFoundException` ke `failed_jobs`).
   - Belum ada `failed(\Throwable $e): void` untuk memperbarui `app_builds`, `app_projects`, dan `managed_apps` menjadi `'failed'`.
   - **Head-of-line blocking**: `BuildApplicationJob` (menit) berbagi antrean `'default'` dengan `IngestAgentLogsJob` (milidetik). Disarankan memisahkan nama queue (`builds` vs `default`).
3. **BUG KRITIS #3 — Polling Build Monitor di `show.blade.php` MATI saat mode Async (`status='queued'`)** (`show.blade.php:153,205-246,419-451`):  
   - Checkbox `Jalankan Langsung (Sync)` (`show.blade.php:153`) **sudah unchecked secara default**, dan `AppBuildController::store():31` sudah mengarahkan jalur normal ke `BuildApplicationJob::dispatch($build)` ketika `QUEUE_CONNECTION=database`.
   - **Namun**, baris `419` hanya merender `<script>` polling jika `@if ($latestBuild && $latestBuild->status === 'building')` — mengabaikan `'queued'` dan `'preparing'`. Status Bar (`L205-224`) dan Terminal (`L227-246`) juga berada di luar `[data-live-region]` dan `live-sync.js:486` (`innerHTML`) tidak mengeksekusi `<script>` baru. Akibatnya user tidak melihat progres `queued -> building -> succeeded/failed` tanpa refresh manual.
4. **Inkonsistensi UI & Controller**:  
   - `ManagedAppController::triggerBuild()` (`L133-163`) sudah async (`BuildApplicationJob::dispatch`), namun tombol di `remote/apps/index.blade.php:400` memaksa `format=onefile` tanpa opsi `clean_build`.
   - `BuildService::createBuild()` L48 mengubah `$project->status = 'building'` bahkan saat `$build->status = 'queued'`, dan `AppBuildController::store()` L50 menampilkan flash identik `"sedang diproses!"` untuk sync maupun async.
   - **Prosedur operasional sebelum menyalakan worker pertama kali**: operator wajib memeriksa/membersihkan `32` job tertumpuk di tabel `jobs` (khususnya `3` build `queued` lama `#27/#29/#31` yang sudah terbuild ulang dan `8` orphan job) agar worker tidak memicu build usang.

### 4.4 Audit Skema `app_builds` untuk Kebutuhan Dashboard Tahap 6

Skema `app_builds` saat ini (`2026_11_22_000001_create_application_builder_tables.php:52-66`) hanya memiliki: `id`, `app_project_id`, `app_revision_id`, `status`, `format`, `engine_version`, `started_at`, `finished_at`, `exit_code`, `artifact_path`, `log_path`, `error_message`, `created_at`, `updated_at`.

Untuk memenuhi 8 metrik Tahap 6 secara jujur dan backward-compatible (migrasi **aditif** baru dengan kolom nullable/default agar `6` record eksisting dan test `AppBuilderTest`/`DashboardTest`/`LiveSyncTest` tetap 100% lulus), diperlukan kolom tambahan:
`execution_mode` (`async`/`sync`), `clean_build` (`boolean`, default `false`), `cache_status` (`hit`/`miss`/`bypassed`), `analysis_duration_ms`, `packaging_duration_ms`, `total_duration_ms`, `artifact_size_bytes`, serta `metrics` (`json` untuk 6 tahap detail, `cache_key`, `dependency_fingerprint`, `spec_reused`, `python_version`, `pyinstaller_version`, `sha256_checksum`, `peak_rss_mb`).

---

## 5. Hasil Benchmark Baseline ONEFILE Sebelum Optimasi (Skenario A — 3 Percobaan + Median)

### 5.1 Metodologi Benchmark

- **Perintah eksak**: `python -m xoose_builder.cli workspace --force` diikuti `python -m xoose_builder.cli build --format onefile` (menggunakan build ID baru per run seperti `BuildService.php`, `--clean` aktif sesuai `builder.py` saat ini).
- **Isolasi & Integritas**: 3 percobaan independen sekuensial (`t0_run1..t0_run3`) pada folder temporer terisolasi `D:\KULIAH\KODINGAN\xoose-loveyou\temp\bench_baseline_t0\` menggunakan manifest default LoveYou (URL/key dummy non-secret, `icon=heart.ico`, `agent.enabled=true`). Folder temporer telah dibersihkan 100% pasca-benchmark tanpa menyentuh `workspace/`, `builds/`, `logs/`, maupun Git.

### 5.2 Tabel Waktu 6 Tahap Build ONEFILE (3 Percobaan + Median)

| Tahap Build | Run 1 (s) | Run 2 (s) | Run 3 (s) | **Median (s)** | **% Total (Median)** |
|---|---:|---:|---:|---:|---:|
| **1. Workspace preparation** (`workspace --force`) | 0,256 | 0,235 | 0,253 | **0,253** | 0,6% |
| **2. PyInstaller Analysis** (startup/spec/`--clean` + `base_library` graph + entry script & 49 std hooks) | 27,213 | 26,381 | 25,530 | **26,381** | 60,5% |
| **3. Dependency collection** (pre-Analysis `--collect-all` + 61 hidden imports + post-graph hooks/reclassify/ctypes/rthooks + `Looking for dynamic libraries`/warn/xref) | 11,754 | 11,511 | 15,225 | **11,754** | 26,9% |
| **4. PYZ archive** (`checking PYZ` → `checking PKG`; `Building PYZ` ketat: median `0,792 s`) | 0,800 | 0,831 | 1,011 | **0,831** | 1,9% |
| **5. EXE assembly** (`Building PKG` median `2,285 s` + `Building EXE` median `0,621 s`) | 2,972 | 2,860 | 3,081 | **2,972** | 6,8% |
| **6. Final artifact generation** (CLI pre-setup `0,200 s` + PyInstaller teardown `0,330 s` + verifikasi/SHA-256/JSON `0,126 s`; SHA-256 murni `0,029 s`) | 0,642 | 0,679 | 0,711 | **0,679** | 1,6% |
| **TOTAL WALL-CLOCK** | **43,636** | **42,489** | **45,810** | **43,636** | **100,0%** |

> **Ringkasan Breakdown Sub-Tahap PyInstaller (Timestamp Log INFO, Median 3 Run)**:
> - **Gabungan Analysis + Dependency Collection (Tahap 2 + 3)**: R1 `38,967 s`, R2 `37,892 s`, R3 `40,755 s` → **Median `38,967 s` (`89,3%` total build)**.
> - Startup + `.spec` write + `--clean` wipe cache: `0,234 s` (`0,234` / `0,203` / `0,241`).
> - Pre-Analysis `--collect-all` (`webview`, `pythonnet`, `PIL`): `2,354 s` (`2,354` / `2,375` / `2,248`).
> - `base_library.zip` graph analysis: `5,572 s` (`5,572` / `5,792` / `5,407`).
> - Entry script (`screenshot_service.py`) + 49 module hooks: `20,386 s` (`21,407` / `20,386` / `19,882`).
> - 61 hidden imports (55 `PIL.*` dari `--collect-all=PIL`): `2,841 s` (`2,841` / `2,715` / `4,486`).
> - Post-graph hooks + binary/data reclassification + ctypes DLLs + rthooks + `base_library.zip`: `4,258 s` (`4,192` / `4,258` / `5,387`).
> - `Looking for dynamic libraries` + `warn-*.txt` + `xref-*.html`: `2,367 s` (`2,367` / `2,163` / `3,104`).
> - `Building PYZ`: `0,831 s` (`0,792 s` strict) | `Building PKG`: `2,285 s` | `Building EXE`: `0,621 s`.
> - **Hook PyInstaller paling lambat (Median 3 Run)**: `hook-anyio.py` (`2,034 s`), `hook-rich.py` (`2,018 s`), `hook-websockets.py` (`1,732 s`), `hook-pickle.py` (`1,716 s`), `hook-cryptography.py` (`1,424 s`), `hook-win32ctypes.core.py` (`1,424 s`), `hook-math.py` (`1,399 s`), `hook-pygments.py` (`1,388 s`), `hook-zoneinfo.py` (`1,161 s`), `hook-pydantic.py` (`0,996 s`), `hook-webview.py` (`0,812 s`).

### 5.3 Ukuran EXE, CPU, RAM, & Smoke Verification

| Metrik | Run 1 | Run 2 | Run 3 | **Median** |
|---|---:|---:|---:|---:|
| **Ukuran ONEFILE `.exe` (bytes)** | 35.583.567 | 35.584.083 | 35.583.547 | **35.583.567** |
| **Ukuran ONEFILE `.exe` (MB)** | 33,935 | 33,936 | 33,935 | **33,935 MB** |
| **Peak Concurrent RSS / Working Set (tree)** | 260,86 MB | 261,09 MB | 261,43 MB | **261,09 MB** |
| **Peak RSS proses utama PyInstaller** | 219,64 MB | 220,38 MB | 221,29 MB | **220,38 MB** |
| **Peak Concurrent Private Bytes (Commit)** | 226,25 MB | 226,66 MB | 226,66 MB | **226,66 MB** |
| **Total CPU Time (tree User + Kernel)** | 37,578 s (`32,63u+4,95k`) | 37,531 s (`32,86u+4,67k`) | 39,219 s (`34,88u+4,34k`) | **37,578 s** (`29,86 s` main + `~7,72 s` 35 helper) |
| **Avg CPU % (1 core / 4-thread system)** | 86,63% / 21,66% | 88,82% / 22,21% | 86,09% / 21,52% | **86,63% / 21,66%** |
| **Peak CPU % (1 core / 4-thread system)** | 181,68% / 45,42% | 169,37% / 42,34% | 158,72% / 39,68% | **169,37% / 42,34%** |
| **Jumlah proses spawned (`cli build` tree)** | 37 | 37 | 37 | **37 proses** |
| **Workspace step Peak RSS / CPU** | 22,53 MB / 0,125 s | 22,46 MB / 0,141 s | 22,20 MB / 0,156 s | **22,46 MB / 0,141 s** |

- **Smoke Verification (3/3 PASS)**: Valid PE32+ (`MZ` + `PE\0\0`, Machine `0x8664` AMD64, Subsystem `2` `WINDOWS_GUI`, 7 sections), PyInstaller `MEI` cookie valid, `CArchive` terbaca utuh (`345` entri PKG: `35` EXTENSION `13,443 MB` comp, `56` BINARY `6,581 MB`, `241` DATA `1,172 MB`, `1` `PYZ.pyz` `12,350 MB`, bootloader+TOC `0,316 MB`), `PYZ.pyz` memuat `1.835` modul, **0 missing required modules** (`webview`, `clr`, `pystray`, `mss`, `PIL._webp`, `supabase`, `httpx`, `pydantic`, `services.*`, `agent.*`), dan **0 missing required datas** (`config.ini`, `resources/heart.ico`, `frontend/src/invite.html`, `frontend/src/yes.html`).

---

## 6. Daftar File yang Perlu Diubah

Seluruh rencana file di bawah mematuhi **7 Aturan Wajib** di `build-improvement.md`: tetap menggunakan **PyInstaller** (bukan Nuitka/pengganti lain), tidak menghapus dependency tanpa uji runtime, **tidak menyentuh source template LoveYou**, tidak menghapus cache/artifact pengguna secara otomatis, tidak menimpa perubahan Git yang belum di-commit, mempertahankan dukungan **ONEFILE & ONEDIR**, dan tidak mengurangi fitur aplikasi.

### 6.1 Repo 1 — `D:\KULIAH\KODINGAN\xoose-loveyou` (Python Build Engine & Dokumentasi)

| File | Aksi | Tahap | Ringkasan Perubahan |
|---|---|---|---|
| `builder/src/xoose_builder/cache.py` | **BARU** | Tahap 1 | `BuildCacheManager`: cache key deterministik (`slug + format + python_ver + pyinstaller_ver + dep_fingerprint`), struktur folder terpisah (`work/`, `specs/`, `locks/`), file lock lintas-proses (`msvcrt.locking` + timeout), deteksi `cache_hit`/`miss`/`invalidated` (`.cache-meta.json`). |
| `builder/src/xoose_builder/spec_generator.py` | **BARU** | Tahap 2 & 3 | Generator `.spec` deterministik dan terkelola untuk `onefile` & `onedir` (`upx=False`), write-if-changed per `cache_key`, konfigurasi hooks/datas/binaries/hiddenimports/excludes/icon yang stabil tanpa `--collect-all` over-broad. |
| `builder/src/xoose_builder/builder.py` | **UBAH** | Tahap 1, 2, 3 | Hapus `--clean` default; tambah `clean_build: bool = False`, `cache_dir`, `spec_dir`; integrasi lock cache & eksekusi terhadap managed `.spec`; parse timestamp PyInstaller untuk mengeluarkan metrik 6 tahap & cache status ke JSON stdout. |
| `builder/src/xoose_builder/cli.py` | **UBAH** | Tahap 1 | Tambah flag CLI `--clean-build`, `--cache-dir`, `--spec-dir` pada subcommand `build`. |
| `builder/src/xoose_builder/manifest.py` | **UBAH** | Tahap 1 | Dukung field opsional `build.clean_build` (default `False`). |
| `builder/src/xoose_builder/workspace.py` | **UBAH RINGAN** | Tahap 1 | Terapkan *write-if-changed* pada `config.ini`, `invite.html`, `yes.html`, dan `.xoose-manifest.json` agar `mtime` stabil saat konfigurasi identik. |
| `builder/src/xoose_builder/browser_bundle.py` | **UBAH (OPSIONAL SEJALAN)** | Tahap 1 & 2 | Hapus `--clean` default & `--collect-all=PIL` pada `xoose-native-host`, gunakan persistent cache/lock (tetap `--onedir --console`). |
| `builder/README.md` | **UBAH** | Tahap 3 | Dokumentasikan persistent cache, `--clean-build`, `--cache-dir`, managed `.spec`, lock cache, dan instruksi build. |
| `builder/tests/test_build_cache.py` | **BARU** | Tahap 1–3 | Unit/integration test untuk cache key, invalidasi fingerprint, file lock konkuren, write-if-changed `.spec`, dan backward compatibility `test_custom_icon_pipeline.py`. |
| `docs/build-performance-benchmark.md` | **BARU** | Tahap 5 | Laporan hasil benchmark lengkap Skenario A–E (median beberapa percobaan + verifikasi 8 fitur LoveYou + instruksi build & queue worker). |

### 6.2 Repo 2 — `D:\laragon\www\xoose` (Laravel Build Pipeline, Queue, & Dashboard)

| File | Aksi | Tahap | Ringkasan Perubahan |
|---|---|---|---|
| `config/application-builder.php` | **UBAH** | Tahap 1 & 4 | Tambah `paths.cache` (`APP_BUILDER_CACHE_PATH`), `paths.specs` (`APP_BUILDER_SPEC_PATH`), serta konfigurasi nama queue build (`build_queue`). |
| `config/queue.php` & `.env.example` | **UBAH** | Tahap 4 | Pastikan `DB_QUEUE_RETRY_AFTER >= 3720` (`> $timeout=3600`) pada driver `database` (tanpa mengganti sistem queue yang sudah berjalan). |
| `database/migrations/<ts>_add_telemetry_to_app_builds_table.php` | **BARU** | Tahap 6 | Migrasi aditif nullable/default: `execution_mode`, `clean_build`, `cache_status`, `analysis_duration_ms`, `packaging_duration_ms`, `total_duration_ms`, `artifact_size_bytes`, `metrics` (JSON). |
| `app/Models/AppBuild.php` | **UBAH** | Tahap 6 | Update `$fillable`, `$casts`, serta helper format durasi & ukuran artefak. |
| `app/Services/BuildService.php` | **UBAH** | Tahap 1, 4, 6 | Terima `cleanBuild` & `executionMode`; simpan `log_path` **sebelum** `$process->run()` (fix live log); teruskan `--cache-dir`, `--spec-dir`, `--clean-build` (jika aktif); bungkus `$process->run()` dengan `try/catch/finally` (cleanup manifest + status `failed`); simpan telemetry JSON & `engine_version`. |
| `app/Jobs/BuildApplicationJob.php` | **UBAH** | Tahap 4 | Tambah `$tries = 1`, `$maxExceptions = 1`, `$deleteWhenMissingModels = true`, method `failed(\Throwable $e)`, guard idempotency, dan dukungan queue `builds`. |
| `app/Http/Controllers/AppBuildController.php` | **UBAH** | Tahap 1, 4, 6 | Terima input `clean_build`, bedakan flash async vs sync, perbaiki `status()` agar live log tampil saat `queued`/`building` + kirim 8 metrik telemetry secara aditif (menjaga 9 key JSON lama). |
| `app/Http/Controllers/Remote/ManagedAppController.php` | **UBAH** | Tahap 1 & 4 | Teruskan `clean_build` (opsional, default `false`) dan `execution_mode='async'` secara eksplisit ke `createBuild()`. |
| `app/Console/Commands/CheckBuilderPathsCommand.php` | **UBAH** | Tahap 1 & 4 | Dukung pengecekan/inisialisasi path `cache` & `specs` serta verifikasi info `QUEUE_CONNECTION` / `DB_QUEUE_RETRY_AFTER` tanpa mematahkan `BuilderPathCheckTest`. |
| `resources/views/builder/show.blade.php` | **UBAH** | Tahap 4 & 6 | Tambah checkbox opsional `Clean Build (Abaikan Cache)`; perjelas keterangan jalur normal Async (`php artisan queue:work`) vs opsi khusus Sync; aktifkan polling Build Monitor untuk status `queued`/`preparing`/`building`; tampilkan 8 metrik Tahap 6 pada Status Bar & Riwayat Kompilasi (jujur `-` untuk build lama). |
| `tests/Feature/AppBuilderTest.php` *(atau `BuildPipelineAsyncTest.php`)* | **UBAH / BARU** | Tahap 4 & 6 | Uji dispatch async vs sync (`Queue::fake()`), flag `clean_build`, live log status endpoint, kompatibilitas `AppBuild`, dan `BuildApplicationJob::failed()`. |

### 6.3 Repo 3 — `D:\KULIAH\KODINGAN\screenshotusingpy` (Source Template LoveYou)

- **0 file diubah.** Sesuai Aturan Wajib (`Jangan mengubah source template LoveYou secara langsung`), seluruh optimasi build dikerjakan pada layer build engine (`xoose-loveyou`) dan pipeline Laravel (`xoose`).

---

## 7. Rencana Implementasi Per Tahap (Tahap 1 s/d Tahap 6)

### Tahap 1 — Optimasi Cache PyInstaller & Lock Konkuren

1. **Hapus `--clean` dari build normal** di `builder.py` (dan `browser_bundle.py`); sediakan flag eksplisit `--clean-build` (`clean_build=False` default) di `cli.py`, `manifest.py`, dan `BuildService.php`.
2. **Skema `cache_key` deterministik** (`cache.py`):
   ```text
   {slug}__{format}__py{major}.{minor}.{micro}__pyi{pyinstaller_ver}__{dep_fingerprint_12hex}
   ```
   `dep_fingerprint` dihitung dari SHA-256 gabungan: daftar versi paket runtime terpasang (`importlib.metadata`), konfigurasi spec (entry point, hidden imports, excludes, datas schema, icon hash, `upx=False`).
3. **Pemisahan direktori permanen** (tanpa pernah menghapus output build lama secara otomatis):
   - Cache workpath: `cache/pyinstaller/work/<cache_key>/`
   - Managed spec: `cache/pyinstaller/specs/<cache_key>/<slug>.spec`
   - Cache lock: `cache/pyinstaller/locks/<cache_key>.lock`
   - Output artefak (tetap kompatibel dengan download Laravel): `builds/<slug>/build_<id>/dist/`
   - Log build: `logs/<slug>_build_<id>.log`
4. **Strategi Lock Cache Konkuren**: gunakan exclusive non-blocking file lock lintas-proses per `cache_key` (`msvcrt.locking` di Windows) dengan polling retry & timeout terkonfigurasi, menulis metadata `{pid, build_id, acquired_at}` pada file lock agar dua build ber-cache-key sama dieksekusi antri dengan aman tanpa merusak `Analysis-00.toc`.
5. **Mekanisme Invalidasi Cache**: setiap perubahan versi Python, versi PyInstaller, versi paket dependency, atau konfigurasi spec otomatis menghasilkan `cache_key` baru (cache miss bersih tanpa merusak cache key lain). Jika admin mencentang `clean_build`, `--clean` diteruskan khusus untuk `cache_key` tersebut (`cache_status = "bypassed"`).
6. **Stabilitas `mtime` Workspace**: terapkan *write-if-changed* pada `workspace.py` agar file `config.ini`, `invite.html`, `yes.html` tidak berubah `mtime` bila kontennya identik.

### Tahap 2 — Optimasi Dependency Collection (Terukur & Tanpa Dugaan)

Dilakukan secara **bertahap satu kelompok per eksperimen** dengan verifikasi otomatis + runtime smoke test setiap langkah:

1. **Langkah 2A — Lepas 3 `--collect-all` (`webview`, `pythonnet`, `PIL`)**:
   - Andalkan hook resmi (`hook-webview.py`, `hook-clr.py`, `hook-clr_loader.py`, `hook-PIL.py`) + hidden imports eksplisit (`webview.platforms.winforms`, `webview.platforms.edgechromium`, `webview.platforms.win32`, `PIL.Image`, `PIL.ImageDraw`, `PIL._webp`, `PIL.WebPImagePlugin`, `PIL.JpegImagePlugin`, `PIL.PngImagePlugin`, `PIL.IcoImagePlugin`, `PIL.BmpImagePlugin`).
   - Filter data/binary non-target pada `.spec`: buang `pywebview-android.jar`, `Python.Runtime.xml`, serta `WebView2Loader.dll` arsitektur non-amd64 (`win-arm64`, `win-x86`).
2. **Langkah 2B — Hapus `--hidden-import=requests` & Exclude Bloat CLI/Non-Windows Terverifikasi**:
   - Hapus `requests` (membebaskan `requests`, `urllib3`, `charset_normalizer`).
   - Exclude terkendali: `pygments`, `rich`, `click`, `httpx._main`, `PIL.AvifImagePlugin`, `PIL._avif`, `PIL.ImageCms`, `PIL._imagingcms`, `PIL.ImageTk`, `PIL.ImageQt`, `PIL._imagingmath`, `PIL._imagingmorph`, `webview.platforms.{android,cocoa,gtk,qt,cef,mshtml}`, `pystray.{_darwin,_xorg,_gtk}`.
3. **Langkah 2C — Evaluasi Hati-Hati Kandidat Berisiko Menengah**:
   - Uji `PIL._imagingft` (pastikan `PIL.ImageDraw` tidak gagal import `ImageFont`).
   - Uji `setuptools` (pastikan `clr_loader`, `webview`, `cryptography`, dan `supabase` tetap berjalan 100% tanpa error).
   - Evaluasi sanitasi `PATH` saat build untuk mencegah masuknya 39 DLL UCRT/`api-ms-win-*` dari `MuMuPlayer` (pastikan EXE tetap berjalan bersih di Windows 10/11).
   - **Tetap pertahankan** `cryptography`, `websockets`, `certifi`, `pydantic_core`, `anyio`, `httpx`, dan seluruh sub-paket `supabase` kecuali dibuktikan 100% aman.
4. **Matriks Verifikasi Wajib 8 Fitur LoveYou (ONEFILE & ONEDIR)**:
   - Launch UI PyWebView (`edgechromium`), System Tray (`pystray` + custom icon), Screenshot MSS, Konversi gambar WebP/JPEG/PNG, Koneksi & autentikasi Supabase, Agent runtime/enrollment/command, Browser Capture (+ `xoose-native-host`), dan Windows Auto-Start.

### Tahap 3 — Optimasi SPEC Terkelola & Stabil

1. Buat `spec_generator.py` untuk menulis satu file `.spec` deterministik per `cache_key` di `cache/pyinstaller/specs/<cache_key>/<slug>.spec` yang mendukung cabang `ONEFILE` dan `ONEDIR` secara konsisten (`upx=False`, icon, datas, binaries filter, hiddenimports, excludes, runtime hooks).
2. Terapkan **write-if-changed** terhadap isi `.spec` berdasarkan SHA-256.
3. Jalankan PyInstaller langsung terhadap `.spec` (`python -m PyInstaller --noconfirm [--clean] --distpath=<build_dist> --workpath=<cache_work> <managed.spec>`), bukan meneruskan ulang argumen CLI ke `screenshot_service.py`, sehingga PyInstaller mempertahankan cache `Analysis-00.toc` dan `PYZ-00.toc` ketika input dan dependency tidak berubah.
4. Perbarui `builder/README.md` dengan arsitektur cache dan spec baru.

### Tahap 4 — Laravel Asynchronous Build & Queue Worker

1. **Konfigurasi Queue Database Aman**: tetapkan `DB_QUEUE_RETRY_AFTER=3720` (`> $timeout=3600`) di `config/queue.php` / `.env` tanpa mengganti driver `database`.
2. **Hardening `BuildApplicationJob`**: tambahkan `$tries = 1`, `$maxExceptions = 1`, `$deleteWhenMissingModels = true`, `failed(\Throwable $e)` untuk update status gagal di `app_builds`/`app_projects`/`managed_apps`, guard idempotency, dan opsi penempatan di queue `builds` agar tidak memblokir `IngestAgentLogsJob`.
3. **Perbaikan `BuildService` & Controller**:
   - Simpan `log_path` ke DB **sebelum** menjalankan `$process->run()` agar live log muncul real-time di Build Monitor.
   - Tambahkan `try/catch/finally` untuk membersihkan temp manifest dan menangani timeout/exception.
   - Pertahankan checkbox `Jalankan Langsung (Sync)` sebagai opsi khusus (default unchecked = jalur normal Async), tambahkan checkbox opsional `Clean Build (Abaikan Cache)`, dan bedakan pesan flash Async vs Sync.
4. **Perbaikan Build Monitor Polling (`show.blade.php`)**: aktifkan polling untuk status `queued`, `preparing`, dan `building` sehingga transisi hingga `succeeded`/`failed` beserta live log tampil otomatis tanpa refresh manual.
5. **Dokumentasi & Prosedur Operasional Queue Worker**:
   - Sebelum menyalakan worker pertama kali di lingkungan lokal, bersihkan/review `32` job usang yang tertumpuk di tabel `jobs`.
   - Perintah worker standar yang didokumentasikan:
     ```bash
     php artisan queue:work --queue=builds,default --tries=1 --timeout=3600
     ```
     *(atau `php artisan queue:work --tries=1 --timeout=3600` bila tetap memakai antrean `default`).*

### Tahap 5 — Pengujian & Benchmarking (Skenario A s/d E)

Menjalankan **minimal 3 percobaan per skenario** pada mesin & konfigurasi manifest identik, mencatat **median** (serta Run 1–3) ke `docs/build-performance-benchmark.md`:

| Skenario | Deskripsi | Metrik Wajib Dicatat |
|---|---|---|
| **A** | Build `ONEFILE` sebelum optimasi | *(Sudah selesai pada Tahap 0: median `43,636 s`, `33,935 MB`)* |
| **B** | Build `ONEFILE` setelah optimasi (cold/fresh cache) | Waktu total, Analysis, Dependency collection, Packaging (PYZ+PKG+EXE), ukuran EXE, CPU & RAM, keberhasilan launch + 8 fitur LoveYou |
| **C** | Build `ONEDIR` setelah optimasi | Sama seperti B + ukuran total direktori & zip |
| **D** | Build ulang tanpa perubahan source (warm cache hit) | Sama seperti B + verifikasi `cache_status=hit` & reuse `Analysis-00.toc` |
| **E** | Build setelah dependency/konfigurasi berubah | Sama seperti B + verifikasi `cache_status=miss`/`invalidated` & cache key baru |

### Tahap 6 — Dashboard Telemetry

1. Jalankan migrasi aditif `app_builds` untuk menyimpan 8 metrik secara permanen dan backward-compatible.
2. Parse output JSON terstruktur dari Python CLI di `BuildService::executeBuild()` dan simpan ke `app_builds`.
3. Ekspos metrik secara aditif di `AppBuildController::status()` tanpa merusak 9 key respons lama.
4. Tampilkan di `resources/views/builder/show.blade.php` (Status Bar & Riwayat Kompilasi):
   - **Build mode** (`ONEFILE`/`ONEDIR` + `Async`/`Sync`)
   - **Cache hit/miss** (`HIT` / `MISS` / `BYPASSED`)
   - **Clean build** (`Aktif` / `Tidak`)
   - **Analysis duration**
   - **Packaging duration**
   - **Total duration**
   - **Ukuran artifact**
   - **Build status** (`queued`, `preparing`, `building`, `succeeded`, `failed`)

---

## 8. Permintaan Persetujuan Sebelum Implementasi

Audit Tahap 0 telah selesai tanpa mengubah satu pun file kode aplikasi. Mohon konfirmasi pengguna untuk melanjutkan ke **Tahap 1 s/d Tahap 6** sesuai rencana di atas, termasuk konfirmasi ringan atas 2 detail operasional berikut:

1. **Isolasi Queue Laravel (Tahap 4)**: Apakah disetujui memisahkan `BuildApplicationJob` ke queue khusus `builds` (dijalankan dengan `php artisan queue:work --queue=builds,default --tries=1 --timeout=3600`) agar tidak memblokir `IngestAgentLogsJob`, atau tetap di antrean `default`?
2. **Pembersihan 32 Job Tertumpuk di SQLite Lokal**: Sebelum menyalakan `php artisan queue:work` pada Tahap 4/5, apakah `8` orphan `BuildApplicationJob` dan `3` build lama (`#27`, `#29`, `#31`) di tabel `jobs` disetujui untuk dibersihkan agar worker tidak mengeksekusi build usang?
