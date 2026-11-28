# Laporan Benchmark & Verifikasi Optimasi PyInstaller Build Engine Xoose–LoveYou (Tahap 1–6)

> **Status Dokumen**: Selesai & Terverifikasi Independen (Tahap 1 s/d Tahap 6).  
> **Lingkungan Uji**: Intel Core i3-1115G4 @ 3.00 GHz (2 Core / 4 Thread), RAM `7,71 GB`, Windows 11 (`10.0.26300-SP0`, AMD64), Python `3.14.10`, PyInstaller `6.22.3` (`pyinstaller-hooks-contrib 2026.10`), PHP `8.5.9`, Laravel `13.43.0`.  
> **Metodologi**: Seluruh skenario B, C1, C2, D, dan E dijalankan secara independen sebanyak **3 percobaan berurutan + perhitungan median** pada direktori temporer terisolasi (`temp/bench_opt_t5/`, telah dibersihkan 100% pasca-pengujian) menggunakan konfigurasi manifest LoveYou identik dengan baseline Skenario A di [`docs/build-performance-audit.md`](build-performance-audit.md) (`slug=loveyou-bench`, `icon=heart.ico`, `image_format=webp`, `agent.enabled=true`, URL/key dummy non-secret, urutan perintah `cli workspace --force` diikuti `cli build`).

---

## 1. Ringkasan Hasil Benchmark (Perbandingan Median Skenario A vs B vs C vs D vs E)

Seluruh angka berikut merupakan hasil pengukuran empiris aktual (median dari 3 percobaan per skenario, tanpa klaim spekulatif):

| Skenario | Deskripsi & Kondisi Cache | Total Wall-Clock (Median) | Delta Waktu vs A | Analysis (Median) | Dependency Collection (Median) | Packaging PYZ+EXE/COLLECT (Median) | Ukuran Artefak (Median) | Delta Ukuran vs A | Peak RAM Tree (Median) | CPU Time Tree (Median) | Cache Hit/Miss | Verifikasi Aplikasi |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| **A (Baseline)** | `ONEFILE` sebelum optimasi (`--clean` paksa, 3x `--collect-all`) | **43,636 s** | — *(baseline)* | 26,381 s | 11,754 s | 3,803 s *(0,831 + 2,972)* | **33,935 MB** *(35.583.567 B)* | — *(baseline)* | 261,09 MB | 37,578 s | Selalu Miss (`--clean`) | **PASS (3/3)** |
| **B (Cold ONEFILE)** | `ONEFILE` pasca-optimasi, `clean_build=True` (`--clean-build`) | **25,185 s** | **-42,3%** *(1,73x lebih cepat)* | 18,836 s | 2,969 s | 2,671 s *(0,463 + 2,208)* | **21,701 MB** *(22.755.043 B)* | **-36,1%** *(-12,234 MB)* | 222,57 MB | 22,391 s | `bypassed` (3/3) | **PASS (3/3)** |
| **C1 (Cold ONEDIR)** | `ONEDIR` pasca-optimasi, `clean_build=True` (`--clean-build`) | **23,927 s** | **-45,2%** *(1,82x lebih cepat)* | 19,007 s | 2,706 s | 1,268 s *(0,448 + 0,820)* | **45,702 MB** dir / **7,218 MB** exe / **22,104 MB** zip | N/A *(format folder)* | 222,21 MB | 20,766 s | `bypassed` (3/3) | **PASS (3/3)** |
| **C2 (Warm ONEDIR)** | `ONEDIR` pasca-optimasi, cache hangat (`clean_build=False`) | **1,392 s** | **-96,8%** *(31,35x lebih cepat)* | 0,621 s | 0,000 s | 0,125 s *(0,016 + 0,109)* | **45,702 MB** dir / **7,218 MB** exe / **22,103 MB** zip | N/A *(format folder)* | 96,86 MB | 0,859 s | **HIT (3/3)** | **PASS (3/3)** |
| **D (Warm ONEFILE)** | `ONEFILE` rebuild **tanpa perubahan source** (setelah 1x warm-up `25,754 s`) | **1,882 s** | **-95,7%** *(23,19x lebih cepat)* | 0,625 s | 0,000 s | 0,530 s *(0,017 + 0,514)* | **21,700 MB** *(22.754.083 B)* | **-36,1%** *(-12,235 MB)* | 99,28 MB | 0,953 s | **HIT (3/3)** | **PASS (3/3)** |
| **E (Dep Change ONEFILE)** | `ONEFILE` setelah **perubahan fingerprint dependency** (invalidasi cache) | **24,800 s** | **-43,2%** *(1,76x lebih cepat)* | 18,700 s | 2,710 s | 2,681 s *(0,444 + 2,247)* | **21,700 MB** *(22.753.982 B)* | **-36,1%** *(-12,235 MB)* | 221,87 MB | 21,953 s | **MISS (3/3)** *(key baru)* | **PASS (3/3)** |

### Sorotan Peningkatan Terbukti

1. **Cold / Clean Build ONEFILE (Skenario A → B)**: Waktu median turun dari **`43,636 s`** menjadi **`25,185 s`** (**`-42,3%` / `1,73x` lebih cepat**), fase Dependency Collection turun **`-74,7%`** (`11,754 s` → `2,969 s`), ukuran `.exe` berkurang **`-12,234 MB` (`-36,1%`)** dari `33,935 MB` menjadi **`21,701 MB`**, jumlah entri PKG turun dari `345` menjadi **`95`**, jumlah modul di `PYZ.pyz` turun dari `1.835` menjadi **`936`**, jumlah proses spawned turun dari `37` menjadi **`21`**, Peak RAM turun **`-14,8%`** (`261,09 MB` → `222,57 MB`), dan CPU time turun **`-40,4%`** (`37,578 s` → `22,391 s`).
2. **Warm Rebuild ONEFILE Tanpa Perubahan Source (Skenario A → D)**: Waktu median turun dari **`43,636 s`** menjadi **`1,882 s`** (**`-95,7%` / `23,19x` lebih cepat** vs baseline, dan **`-92,5%` / `13,38x` lebih cepat** vs cold optimized B). `Analysis-00.toc`, `PYZ-00.toc`, dan managed `.spec` dipakai ulang 100% (`cache_hit=True`, `spec_reused=True`, `dependency_ms=0`) walaupun `cli workspace --force` tetap dijalankan sebelum build berkat mekanisme in-place sync + *write-if-changed*. Peak RAM turun **`-62,0%`** (`99,28 MB`) dan CPU time turun **`-97,5%`** (`0,953 s`, hanya `3` proses).
3. **ONEDIR Pasca-Optimasi (Skenario C1 & C2)**: Cold ONEDIR selesai dalam median **`23,927 s`** (`-45,2%` vs A) dan Warm ONEDIR dalam **`1,392 s`** (`-96,8%` vs A / `31,35x` lebih cepat).
4. **Invalidasi Cache Aman Saat Dependency Berubah (Skenario E)**: Setiap perubahan fingerprint menghasilkan `cache_key` baru yang terisolasi (`cache_hit=False`, `cache_status="miss"`, median **`24,800 s`**), sementara direktori cache Skenario D sebelumnya (`loveyou-bench__onefile__py3.14.10__pyi6.22.3__18d39b7c362a`) terverifikasi **100% utuh** (`Analysis-00.toc` tidak berubah mtime; uji balik ke fingerprint semula kembali mencetak **`cache_hit=True`** dalam **`1,832 s`**).
5. **Pembersihan Bloat & DLL Anomali**: `0` modul bloat terlarang (`pygments`, `rich`, `click`, `requests`, `PyInstaller`, `pefile`, `setuptools`, `PIL._avif`) dan **`0` DLL UCRT/`api-ms-win-*` pihak ketiga** (sebelumnya `39` DLL tertarik dari `MuMuPlayer` di `PATH`) di dalam artefak ONEFILE maupun ONEDIR.

---

## 2. Tabel Rinci 3 Percobaan + Median per Skenario

### 2.1 Skenario A — Baseline ONEFILE Sebelum Optimasi *(Sumber: [`docs/build-performance-audit.md`](build-performance-audit.md))*

| Metrik | Run 1 | Run 2 | Run 3 | **Median** |
|---|---:|---:|---:|---:|
| Workspace preparation (`workspace --force`) | 0,256 s | 0,235 s | 0,253 s | **0,253 s** |
| PyInstaller Analysis | 27,213 s | 26,381 s | 25,530 s | **26,381 s** |
| Dependency collection | 11,754 s | 11,511 s | 15,225 s | **11,754 s** |
| Packaging — PYZ archive | 0,800 s | 0,831 s | 1,011 s | **0,831 s** |
| Packaging — EXE assembly (PKG + EXE) | 2,972 s | 2,860 s | 3,081 s | **2,972 s** |
| Final artifact generation & teardown | 0,642 s | 0,679 s | 0,711 s | **0,679 s** |
| **Total Wall-Clock** | **43,636 s** | **42,489 s** | **45,810 s** | **43,636 s** |
| Ukuran ONEFILE `.exe` | 33,935 MB *(35.583.567 B)* | 33,936 MB *(35.584.083 B)* | 33,935 MB *(35.583.547 B)* | **33,935 MB** *(35.583.567 B)* |
| Peak RAM Tree (RSS) / Peak Commit | 260,86 / 226,25 MB | 261,09 / 226,66 MB | 261,43 / 226,66 MB | **261,09 / 226,66 MB** |
| Total CPU Time Tree (User + Kernel) | 37,578 s | 37,531 s | 39,219 s | **37,578 s** |
| Proses Spawned / Cache Status / Verifikasi | 37 / `--clean` / PASS | 37 / `--clean` / PASS | 37 / `--clean` / PASS | **37 / Miss / PASS (3/3)** |

### 2.2 Skenario B — Optimized ONEFILE (Cold / Clean Build, `--clean-build`)

| Metrik | Run 1 (`b_run1`) | Run 2 (`b_run2`) | Run 3 (`b_run3`) | **Median** |
|---|---:|---:|---:|---:|
| Workspace preparation (`workspace --force`) | 0,237 s | 0,677 s | 0,162 s | **0,237 s** |
| PyInstaller Analysis | 19,124 s | 18,281 s | 18,836 s | **18,836 s** |
| Dependency collection | 3,409 s | 2,969 s | 2,825 s | **2,969 s** |
| Packaging — PYZ archive | 0,476 s | 0,463 s | 0,440 s | **0,463 s** |
| Packaging — PKG + EXE assembly | 2,387 s | 2,208 s | 2,202 s | **2,208 s** |
| Packaging Total (`PYZ + PKG + EXE`) | 2,863 s | 2,671 s | 2,642 s | **2,671 s** |
| Final artifact & teardown | 0,361 s | 0,370 s | 0,389 s | **0,370 s** |
| **Total Wall-Clock** | **26,238 s** | **25,185 s** | **25,070 s** | **25,185 s** |
| Ukuran ONEFILE `.exe` | 21,701 MB *(22.755.047 B)* | 21,700 MB *(22.754.276 B)* | 21,701 MB *(22.755.043 B)* | **21,701 MB** *(22.755.043 B)* |
| Peak RAM Tree (RSS) / Peak Commit | 221,73 / 185,56 MB | 222,57 / 185,55 MB | 222,87 / 186,41 MB | **222,57 / 185,56 MB** |
| Total CPU Time Tree (User + Kernel) | 22,797 s *(20,59u+2,20k)* | 22,000 s *(19,52u+2,48k)* | 22,391 s *(19,97u+2,42k)* | **22,391 s** |
| Proses Spawned / Cache Status / Spec Reused | 21 / `bypassed` / False | 21 / `bypassed` / True | 21 / `bypassed` / True | **21 / `bypassed` / PASS (3/3)** |

### 2.3 Skenario C — Optimized ONEDIR (C1 Cold/Clean & C2 Warm Cached)

#### C1. Optimized ONEDIR — Cold / Clean Build (`--format onedir --clean-build`)

| Metrik | Run 1 (`c_cold_run1`) | Run 2 (`c_cold_run2`) | Run 3 (`c_cold_run3`) | **Median** |
|---|---:|---:|---:|---:|
| Workspace preparation (`workspace --force`) | 0,192 s | 0,236 s | 0,167 s | **0,192 s** |
| PyInstaller Analysis | 19,576 s | 19,007 s | 18,337 s | **19,007 s** |
| Dependency collection | 2,699 s | 2,712 s | 2,706 s | **2,706 s** |
| Packaging — PYZ archive | 0,448 s | 0,458 s | 0,445 s | **0,448 s** |
| Packaging — EXE + COLLECT | 0,820 s | 0,900 s | 0,782 s | **0,820 s** |
| Packaging Total (`PYZ + EXE + COLLECT`) | 1,268 s | 1,358 s | 1,227 s | **1,268 s** |
| Final artifact & teardown | 0,349 s | 0,369 s | 0,353 s | **0,353 s** |
| **Total Wall-Clock** | **24,287 s** | **23,927 s** | **23,017 s** | **23,927 s** |
| Ukuran Dist Folder / EXE Stub / ZIP | 45,702 / 7,218 / 22,104 MB | 45,702 / 7,218 / 22,104 MB | 45,702 / 7,218 / 22,103 MB | **45,702 MB** *(47.921.828 B)* / **7,218 MB** / **22,104 MB** |
| Peak RAM Tree (RSS) / Peak Commit | 221,74 / 185,39 MB | 222,42 / 184,93 MB | 222,21 / 185,56 MB | **222,21 / 185,39 MB** |
| Total CPU Time Tree (User + Kernel) | 21,266 s *(18,88u+2,39k)* | 20,766 s *(18,38u+2,39k)* | 20,188 s *(17,63u+2,56k)* | **20,766 s** |
| Proses Spawned / Cache Status / Verifikasi | 21 / `bypassed` / PASS | 21 / `bypassed` / PASS | 21 / `bypassed` / PASS | **21 / `bypassed` / PASS (3/3)** |

#### C2. Optimized ONEDIR — Warm Cached Rebuild (`--format onedir`, `clean_build=False`)

| Metrik | Run 1 (`c_warm_run1`) | Run 2 (`c_warm_run2`) | Run 3 (`c_warm_run3`) | **Median** |
|---|---:|---:|---:|---:|
| Workspace preparation (`workspace --force`) | 0,168 s | 0,170 s | 0,158 s | **0,168 s** |
| PyInstaller Analysis (TOC reuse check) | 0,630 s | 0,610 s | 0,621 s | **0,621 s** |
| Dependency collection | 0,000 s | 0,000 s | 0,000 s | **0,000 s** |
| Packaging — PYZ archive | 0,027 s | 0,016 s | 0,016 s | **0,016 s** |
| Packaging — EXE + COLLECT | 0,118 s | 0,109 s | 0,091 s | **0,109 s** |
| Packaging Total (`PYZ + EXE + COLLECT`) | 0,145 s | 0,125 s | 0,107 s | **0,125 s** |
| Final artifact & teardown | 0,291 s | 0,266 s | 0,275 s | **0,275 s** |
| **Total Wall-Clock** | **1,465 s** | **1,392 s** | **1,374 s** | **1,392 s** |
| Ukuran Dist Folder / EXE Stub / ZIP | 45,702 / 7,218 / 22,103 MB | 45,702 / 7,218 / 22,103 MB | 45,702 / 7,218 / 22,103 MB | **45,702 MB** *(47.921.828 B)* / **7,218 MB** / **22,103 MB** |
| Peak RAM Tree (RSS) / Peak Commit | 96,86 / 66,70 MB | 99,26 / 67,56 MB | 96,37 / 66,58 MB | **96,86 / 66,70 MB** |
| Total CPU Time Tree (User + Kernel) | 0,812 s *(0,47u+0,34k)* | 0,859 s *(0,55u+0,31k)* | 0,891 s *(0,52u+0,38k)* | **0,859 s** |
| Proses Spawned / Cache Hit / Verifikasi | 3 / `hit` (`True`) / PASS | 3 / `hit` (`True`) / PASS | 3 / `hit` (`True`) / PASS | **3 / HIT (3/3) / PASS (3/3)** |

### 2.4 Skenario D — Optimized ONEFILE Rebuild Tanpa Perubahan Source (Warm Cache Hit)

> **Build Warm-Up (`d_warmup`, cache awal kosong)**: Total `25,754 s` (`Analysis 19,511 s`, `Dep 2,719 s`, `Packaging 2,765 s`, `cache_hit=False`, `cache_status="miss"`, `cache_key=loveyou-bench__onefile__py3.14.10__pyi6.22.3__18d39b7c362a`). Tiga percobaan cached rebuild di bawah masing-masing tetap menjalankan `cli workspace --force` diikuti `cli build --format onefile`.

| Metrik | Run 1 (`d_run1`) | Run 2 (`d_run2`) | Run 3 (`d_run3`) | **Median** |
|---|---:|---:|---:|---:|
| Workspace preparation (`workspace --force`) | 0,169 s | 0,158 s | 0,160 s | **0,160 s** |
| PyInstaller Analysis (TOC reuse check) | 0,625 s | 0,620 s | 0,693 s | **0,625 s** |
| Dependency collection | 0,000 s | 0,000 s | 0,000 s | **0,000 s** |
| Packaging — PYZ archive | 0,031 s | 0,016 s | 0,017 s | **0,017 s** |
| Packaging — PKG + EXE assembly | 0,597 s | 0,514 s | 0,488 s | **0,514 s** |
| Packaging Total (`PYZ + PKG + EXE`) | 0,628 s | 0,530 s | 0,505 s | **0,530 s** |
| Final artifact & teardown | 0,281 s | 0,286 s | 0,302 s | **0,286 s** |
| **Total Wall-Clock** | **1,915 s** | **1,810 s** | **1,882 s** | **1,882 s** |
| Ukuran ONEFILE `.exe` | 21,700 MB *(22.754.083 B)* | 21,700 MB *(22.754.083 B)* | 21,700 MB *(22.754.083 B)* | **21,700 MB** *(22.754.083 B)* |
| Peak RAM Tree (RSS) / Peak Commit | 99,19 / 69,11 MB | 101,26 / 68,34 MB | 99,28 / 68,18 MB | **99,28 / 68,34 MB** |
| Total CPU Time Tree (User + Kernel) | 0,906 s *(0,59u+0,31k)* | 0,953 s *(0,61u+0,34k)* | 1,062 s *(0,72u+0,34k)* | **0,953 s** |
| Proses Spawned / Cache Hit / Spec Reused | 3 / `hit` (`True`) / True | 3 / `hit` (`True`) / True | 3 / `hit` (`True`) / True | **3 / HIT (3/3) / PASS (3/3)** |

### 2.5 Skenario E — Optimized ONEFILE Setelah Perubahan Dependency Fingerprint (Invalidasi Cache)

> Dijalankan di dalam direktori cache yang sama dengan Skenario D (`cache_d`) sambil mensimulasikan 3 perubahan fingerprint dependency/konfigurasi berbeda (`XOOSE_BUILDER_FINGERPRINT_SALT=dep-change-v1..v3`).

| Metrik | Run 1 (`e_run1`) | Run 2 (`e_run2`) | Run 3 (`e_run3`) | **Median** |
|---|---:|---:|---:|---:|
| Cache Key Baru (Suffix 12-hex) | `...__d96665b5fbe2` | `...__7067bcbd1cb7` | `...__188a1b1efd58` | **3 key unik** *(≠ `18d39b7c362a`)* |
| Workspace preparation (`workspace --force`) | 0,173 s | 0,169 s | 0,164 s | **0,169 s** |
| PyInstaller Analysis | 18,200 s | 19,788 s | 18,700 s | **18,700 s** |
| Dependency collection | 2,707 s | 2,742 s | 2,710 s | **2,710 s** |
| Packaging — PYZ archive | 0,434 s | 0,468 s | 0,444 s | **0,444 s** |
| Packaging — PKG + EXE assembly | 2,247 s | 2,294 s | 2,231 s | **2,247 s** |
| Packaging Total (`PYZ + PKG + EXE`) | 2,681 s | 2,762 s | 2,675 s | **2,681 s** |
| Final artifact & teardown | 0,365 s | 0,356 s | 0,359 s | **0,359 s** |
| **Total Wall-Clock** | **24,326 s** | **26,014 s** | **24,800 s** | **24,800 s** |
| Ukuran ONEFILE `.exe` | 21,701 MB *(22.754.748 B)* | 21,698 MB *(22.752.324 B)* | 21,700 MB *(22.753.982 B)* | **21,700 MB** *(22.753.982 B)* |
| Peak RAM Tree (RSS) / Peak Commit | 221,32 / 184,51 MB | 221,87 / 184,49 MB | 222,07 / 184,68 MB | **221,87 / 184,51 MB** |
| Total CPU Time Tree (User + Kernel) | 21,516 s *(19,48u+2,03k)* | 22,984 s *(20,02u+2,97k)* | 21,953 s *(19,66u+2,30k)* | **21,953 s** |
| Proses Spawned / Cache Status / Verifikasi | 21 / `miss` (`False`) / PASS | 21 / `miss` (`False`) / PASS | 21 / `miss` (`False`) / PASS | **21 / MISS (3/3) / PASS (3/3)** |

- **Uji Integritas Cache Sebelumnya (Non-Korup)**: Direktori cache Skenario D (`loveyou-bench__onefile__py3.14.10__pyi6.22.3__18d39b7c362a`) terverifikasi `Analysis-00.toc` utuh (`mtime` tidak berubah). Saat build dijalankan ulang dengan fingerprint Skenario D (`d_postcheck`), engine langsung kembali mencetak **`cache_hit=True`** dalam **`1,832 s`**.

---

## 3. Matriks Verifikasi 8 Fitur LoveYou pada Artefak Teroptimasi

Seluruh pengujian di bawah dijalankan pada artefak hasil kompilasi **ONEFILE** maupun **ONEDIR** dengan environment `PATH` Windows OS minimal (`C:\Windows\system32;C:\Windows;C:\Windows\System32\Wbem` — **tanpa Python instalasi lokal maupun PATH developer**) guna memastikan nol ketergantungan tersembunyi pada mesin build:

### 3.1 Smoke Launch Binary Aktual (`loveyou-bench.exe`)

| Artefak Diuji | Validasi PE32+ & Arsip | Uji `--help` (Exit Code / Waktu) | Uji Live Launch 4,5 dtk (Minimal OS PATH) | Status |
|---|---|---|---|---|
| **ONEFILE** (`build_d_run1/dist/loveyou-bench.exe`) | AMD64 (`0x8664`), `WINDOWS_GUI`, `95` entri PKG, `936` modul PYZ, `0` missing mods/datas, `0` bloat, `0` spurious UCRT DLL | Exit **`0`** (`1,390 s`, `stderr` kosong) | Proses tetap aktif stabil setelah `4,5 s` (ekstraksi MEI + boot Python + import runtime sukses tanpa crash), lalu dihentikan bersih via `taskkill /F /T` | **PASS** |
| **ONEDIR** (`build_c_warm_run1/dist/loveyou-bench/loveyou-bench.exe`) | AMD64 (`0x8664`), `WINDOWS_GUI`, `84` file bundle, `936` modul PYZ, `0` missing mods/datas, `0` bloat, `0` spurious UCRT DLL | Exit **`0`** (`0,560 s`, `stderr` kosong) | Proses tetap aktif stabil setelah `4,5 s` tanpa crash DLL/ImportError, lalu dihentikan bersih via `taskkill /F /T` | **PASS** |

### 3.2 Matriks Verifikasi Runtime 8 Fitur Wajib LoveYou (Frozen ONEFILE & ONEDIR Probe)

| # | Fitur Wajib LoveYou | Modul, DLL, & Data yang Diverifikasi Live di Dalam Frozen Runtime | ONEFILE | ONEDIR |
|---:|---|---|:-:|:-:|
| 1 | **PyWebView UI** | `webview`, `webview.platforms.{winforms,edgechromium,win32}`, `clr`, `pythonnet`, `clr_loader`, `bottle`, `proxy_tools`, `EdgeChrome` + `BrowserView`, `Microsoft.Web.WebView2.{Core,WinForms}.dll`, `win-x64/native/WebView2Loader.dll`, `frontend/src/{invite,yes}.html` | **PASS** | **PASS** |
| 2 | **System Tray (`pystray`)** | `pystray`, `pystray._win32`, memuat `resources/heart.ico` (`64x64` RGBA), menggambar fallback geometris via `PIL.ImageDraw` (`ellipse` + `polygon`), inisialisasi `pystray.Icon` | **PASS** | **PASS** |
| 3 | **MSS Screenshot** | `mss`, `mss.windows`, `mss.tools` (`monitors=1`, binding Win32 GDI valid, `to_png=83 B` sukses; *catatan*: panggilan GDI `BitBlt` terblokir di sesi desktop terkunci/headless secara identik pada Python non-frozen) | **PASS** | **PASS** |
| 4 | **Konversi Format Gambar (`PIL`)** | Encode & decode ulang 4 format in-memory: **JPEG** (`692 B`), **WebP** (`82 B`), **PNG** (`186 B`), **ICO** (`139 B`) menggunakan `PIL._imaging` + `PIL._webp` | **PASS** | **PASS** |
| 5 | **Koneksi Supabase** | `supabase 2.34.1`, `supabase_auth`, `postgrest`, `storage3`, `realtime`, `supabase_functions`, `httpx 0.28.1`, `httpcore`, `anyio`, `certifi/cacert.pem` (`235.863 B`), `cryptography`, `jwt`, `websockets`, inisialisasi `supabase.create_client()` & `httpx.Client(verify=cacert)` | **PASS** | **PASS** |
| 6 | **Agent & Pydantic** | `pydantic 2.14.3`, `pydantic_core`, `schemas.service_schemas.ScreenshotServiceConfig` tervalidasi, seluruh `8` modul `agent.*` (`identity`, `api_client`, `enrollment`, `command_executor`, `config_sync`, `realtime_listener`, `updater`, `runtime`) | **PASS** | **PASS** |
| 7 | **Browser Capture** | `services.browser_capture.BrowserCaptureService`, `agent.native_bridge`, serta seluruh layanan modular (`services.{manager,screenshot,sync,tray,ui}`) | **PASS** | **PASS** |
| 8 | **Windows Auto-Start** | `winreg` baca `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (`14` entri terbaca tanpa mutasi), `screenshot_service.register_startup` & `unregister_startup` tersedia | **PASS** | **PASS** |

---

## 4. Verifikasi Automated Test Suites & Live Dashboard UI (Tahap 4 & 6)

### 4.1 Test Suites Lintas 3 Repository & Kepatuhan Aturan Wajib

| Repository | Pemeriksaan | Hasil Aktual |
|---|---|---|
| `D:\KULIAH\KODINGAN\screenshotusingpy` | Aturan Wajib (Source Template Untouched) + `pytest -v` | **0 perubahan baru pada Tahap 1–6** (hanya file pra-Tahap 0 custom icon; mtime terakhir `03:47 AM`) \| **`33 passed` (`28,86 s`, 0 failed)** |
| `D:\KULIAH\KODINGAN\xoose-loveyou\builder` | `pytest -v` (termasuk `test_build_cache.py` & `test_custom_icon_pipeline.py`) | **`34 passed, 12 subtests passed` (`6,48 s`, 0 failed)** |
| `D:\laragon\www\xoose` | `npm run build` | **PASS (`903 ms`, 0 error)** — `app-B5nRDzcT.css` (`102,65 kB`), `app-CdNjoGny.js` (`234,55 kB`) |
| `D:\laragon\www\xoose` | `php artisan builder:check` | **Exit `0`** — seluruh 8 direktori (`template`, `engine`, `workspace`, `builds`, `cache`, `specs`, `logs`, `temp`) `[OK]`, `Queue: database (queue=builds, retry_after=3900s, build_timeout=3600s)` |
| `D:\laragon\www\xoose` | `php artisan test --compact` | **`92 passed, 0 failed` (`1.577 assertions`, `13,86 s`)** |
| `D:\laragon\www\xoose` | Audit Statis Blade (`show.blade.php` & seluruh view terubah) | **`0` em dash (`—`)**, **`0` klaim performa tanpa bukti** |

### 4.2 Verifikasi Live Browser UI (`resources/views/builder/show.blade.php`)

Diujikan via Playwright (Chrome headless) terhadap server sementara `php artisan serve --host=127.0.0.1 --port=8016` yang terhubung ke salinan SQLite terisolasi (database produksi lokal tidak dimodifikasi, server dihentikan via `taskkill /F /T`, dan salinan SQLite dihapus bersih):

- **Desktop (`1440×900`) — Halaman Telemetry (`succeeded` build dengan angka real Skenario D & B)**:
  - HTTP `200`, `0` console errors, `0` page errors, `0` failed requests, `0 px` horizontal overflow, `0` em dash.
  - Checkbox `Jalankan Langsung (Sync)` **unchecked secara default** (`checked=false`); checkbox `Clean Build (abaikan cache PyInstaller)` tersedia (`checked=false`).
  - Kotak perintah worker menampilkan `php artisan queue:work --queue=builds,default --tries=1 --timeout=3600` beserta tombol `Salin Perintah`.
  - Kartu Telemetry Build Monitor merender penuh seluruh metrik aktual: `Build Status: SUCCEEDED`, `Build Mode: ONEFILE / Async`, `Cache: Cache Hit`, `Clean Build: Tidak`, `Analysis Duration: 625 ms`, `Packaging Duration: 530 ms`, `Total Duration: 1.88 s`, `Ukuran Artifact: 21.70 MB`.
- **Desktop (`1440×900`) — Halaman Antrean Async (`queued` build)**:
  - Banner worker otomatis menyorot dengan tema Ochre-Amber (`bg-[#FEF7E6] border-[#E7C87E] text-[#8A4B08]`): `"Build #36 menunggu di antrean queue 'builds'. Jalankan worker di terminal: php artisan queue:work --queue=builds,default --tries=1 --timeout=3600"`.
  - Live polling aktif (`polling...`) dan terverifikasi mengirim request ke `/builder/builds/{id}/status` dengan respons HTTP `200` (`0` error).
- **Mobile (`390×844`)**:
  - HTTP `200`, `0 px` horizontal overflow pada kedua halaman, `0` console/page errors, dan `29/29` elemen kontrol interaktif yang terlihat memenuhi target sentuh `>= 44 px`.

---

## 5. Daftar File yang Diubah di Setiap Repository

### 5.1 `D:\KULIAH\KODINGAN\xoose-loveyou` (Python Build Engine & Dokumentasi)

| File | Status | Ringkasan Perubahan |
|---|---|---|
| `builder/src/xoose_builder/cache.py` | **BARU** | `BuildCacheManager`, skema `cache_key` deterministik (tanpa `build_id`, `<=120` karakter), `compute_dependency_fingerprint`, persistent `work/` & `meta.json`, serta OS-enforced cross-process/thread `CacheLock` (`msvcrt.locking`). |
| `builder/src/xoose_builder/spec_generator.py` | **BARU** | Generator `.spec` terkelola & deterministik untuk `onefile` dan `onedir` (*write-if-changed* via SHA-256), hidden imports & excludes berbasis bukti, filter binary/data aman, `upx=False`. |
| `builder/src/xoose_builder/builder.py` | **DIUBAH** | Hapus `--clean` default, tambah `clean_build`/`cache_dir`/`spec_dir`, sanitasi Windows `PATH` (`build_sanitized_windows_path`), eksekusi terhadap managed `.spec` di bawah lock, parser durasi tahap PyInstaller ke telemetry JSON. |
| `builder/src/xoose_builder/cli.py` | **DIUBAH** | Tambah flag CLI `--clean-build`, `--cache-dir`, `--spec-dir` pada subcommand `build` serta pengukuran `workspace_ms`. |
| `builder/src/xoose_builder/manifest.py` | **DIUBAH** | Dukung field opsional `build.clean_build` (default `False`). |
| `builder/src/xoose_builder/workspace.py` | **DIUBAH** | In-place sync + *write-if-changed* pada `create_workspace(..., force=True)` dan `_apply_configuration()` agar `mtime` stabil saat konfigurasi tidak berubah (menjaga cache hit sekaligus mempertahankan custom `.ico`). |
| `builder/tests/test_build_cache.py` | **BARU** | 12 pengujian unit & integrasi: cache key, invalidasi fingerprint, cross-process/cross-thread lock, sanitasi PATH, managed `.spec` onefile/onedir, cache lifecycle, dan preservasi mtime workspace. |
| `builder/tests/test_custom_icon_pipeline.py` | **DIUBAH** | Pembaruan asersi pada `test_build_invokes_pyinstaller_with_custom_icon_flag` untuk memverifikasi managed `.spec` berisi custom icon & `resources` datas. |
| `builder/README.md` | **DIUBAH** | Dokumentasi struktur folder terpisah (`cache/`, `specs/`, `builds/`, `logs/`), flag CLI baru, dan perintah queue worker Laravel. |
| `docs/build-performance-audit.md` | **BARU (Tahap 0)** | Laporan audit menyeluruh & baseline Skenario A. |
| `docs/build-performance-benchmark.md` | **BARU (Tahap 5)** | Laporan hasil benchmark Skenario A–E, verifikasi 8 fitur, QA lintas repo, dan panduan operasional ini. |

### 5.2 `D:\laragon\www\xoose` (Laravel Queue Pipeline & Dashboard Telemetry)

| File | Status | Ringkasan Perubahan |
|---|---|---|
| `config/application-builder.php` | **DIUBAH** | Menambahkan `paths.cache`, `paths.specs`, dan `queue_name` (`APP_BUILDER_QUEUE`, default `builds`). |
| `config/queue.php`, `.env.example`, `.env` | **DIUBAH** | Menaikkan `DB_QUEUE_RETRY_AFTER` default menjadi `3900` detik (`> $timeout=3600`) untuk mencegah eksekusi build ganda pada driver `database`, serta konfigurasi `APP_BUILDER_QUEUE=builds`. |
| `app/Console/Commands/CheckBuilderPathsCommand.php` | **DIUBAH** | Auto-create direktori runtime writable (`cache`, `specs`, `workspace`, `builds`, `logs`, `temp`) bila belum ada dan menampilkan ringkasan keamanan konfigurasi queue. |
| `database/migrations/2026_11_29_000001_add_telemetry_to_app_builds_table.php` | **BARU** | Migrasi aditif kolom telemetry pada `app_builds`: `execution_mode`, `clean_build`, `cache_hit`, `cache_key`, `analysis_duration_ms`, `packaging_duration_ms`, `total_duration_ms`, `artifact_size_bytes`, `telemetry` (JSON). |
| `app/Models/AppBuild.php` | **DIUBAH** | Update `$fillable`/`$casts` serta helper `isActive()`, `formatDurationMs()`, `formatBytes()`, dan accessor telemetry terformat. |
| `app/Jobs/BuildApplicationJob.php` | **DIUBAH** | `$tries = 1`, `$maxExceptions = 1`, `$timeout = 3600`, `$deleteWhenMissingModels = true`, dispatch ke queue `builds`, guard idempotency, dan handler `failed(\Throwable)`. |
| `app/Services/BuildService.php` | **DIUBAH** | Mendukung `cleanBuild` & `executionMode`; menyimpan `log_path` **sebelum** `$process->run()` (memperbaiki live log streaming); meneruskan `--cache-dir`, `--spec-dir`, `--clean-build`; `try/catch/finally` pembersihan temp manifest; parsing dan penyimpanan telemetry JSON dari Python CLI. |
| `app/Http/Controllers/AppBuildController.php` | **DIUBAH** | Jalur normal Async (`BuildApplicationJob::dispatch`) tanpa memblokir request browser, opsi opt-in `run_sync` & `clean_build`, serta endpoint `status()` mengembalikan live log dan seluruh metrik telemetry. |
| `app/Http/Controllers/Remote/ManagedAppController.php` | **DIUBAH** | Meneruskan `cleanBuild` dan `executionMode: 'async'` pada `triggerBuild()`. |
| `resources/views/builder/show.blade.php` | **DIUBAH** | Checkbox `Jalankan Langsung (Sync)` unchecked default, checkbox `Clean Build`, kotak panduan perintah `php artisan queue:work`, perbaikan polling Build Monitor (`queued`/`preparing`/`building`), serta tampilan telemetry aktual pada Build Monitor & Riwayat Kompilasi. |
| `tests/Feature/BuildPipelineOptimizationTest.php` | **BARU** | 8 feature test mencakup async dispatch pada queue `builds`, sync opt-in, `BuildApplicationJob` retry/failed guard, live log `log_path` pre-save + parsing telemetry, endpoint `status()`, dan tampilan Blade Tahap 6. |

### 5.3 `D:\KULIAH\KODINGAN\screenshotusingpy` (Source Template LoveYou)

- **0 file diubah.** Mematuhi Aturan Wajib agar source template LoveYou tidak dimodifikasi secara langsung.

---

## 6. Instruksi Menjalankan Build & Queue Worker

### 6.1 Menjalankan Queue Worker Laravel (Jalur Normal Asynchronous)

Sebelum memicu build dari Dashboard Web Xoose (`http://127.0.0.1:8000/builder/projects/<id>`), jalankan worker queue pada terminal terpisah di direktori `D:\laragon\www\xoose`:

```powershell
cd D:\laragon\www\xoose
php artisan queue:work --queue=builds,default --tries=1 --timeout=3600
```

> **Catatan Konfigurasi**:
> - Queue `builds` diprioritaskan terpisah dari `default` (`IngestAgentLogsJob`) agar build tidak menyebabkan *head-of-line blocking*.
> - Pastikan `QUEUE_CONNECTION=database` dan `DB_QUEUE_RETRY_AFTER=3900` (`> --timeout=3600`) aktif di `.env`. Anda dapat memverifikasinya kapan saja lewat `php artisan builder:check`.

### 6.2 Memicu Build Melalui Dashboard Xoose

1. **Jalur Normal — Asynchronous Queue (Direkomendasikan)**:
   - Pilih format distribusi (`onedir` atau `onefile`).
   - Biarkan checkbox **`Jalankan Langsung (Sync)`** dalam kondisi **tidak dicentang**.
   - Biarkan **`Clean Build`** tidak dicentang untuk memanfaatkan cache PyInstaller persisten.
   - Klik **`Mulai Kompilasi Build`**. Request langsung kembali tanpa memblokir browser; Build Monitor otomatis melakukan polling status (`queued` → `building` → `succeeded`/`failed`) beserta live log dan telemetry.
2. **Opsi Khusus — Synchronous Mode (Opt-In)**:
   - Centang **`Jalankan Langsung (Sync)`** hanya jika Anda tidak menyalakan `php artisan queue:work` dan ingin menjalankan build langsung pada request saat ini.
3. **Opsi Khusus — Clean Build (Abaikan Cache)**:
   - Centang **`Clean Build (abaikan cache PyInstaller)`** hanya saat ingin membangun ulang cache `workpath` dari nol untuk kombinasi konfigurasi tersebut. Output artefak build lama pada folder `builds/` **tidak akan dihapus**.

### 6.3 Menjalankan Build Langsung Melalui Python CLI (`xoose-builder`)

```powershell
# 1. Build normal (memanfaatkan persistent cache & managed .spec)
python -m xoose_builder.cli build `
  --manifest "D:/KULIAH/KODINGAN/xoose-loveyou/temp/manifest.json" `
  --workspace-root "D:/KULIAH/KODINGAN/xoose-loveyou/workspace" `
  --output-dir "D:/KULIAH/KODINGAN/xoose-loveyou/builds" `
  --logs-dir "D:/KULIAH/KODINGAN/xoose-loveyou/logs" `
  --cache-dir "D:/KULIAH/KODINGAN/xoose-loveyou/cache" `
  --spec-dir "D:/KULIAH/KODINGAN/xoose-loveyou/specs" `
  --build-id "101" `
  --format onefile

# 2. Clean build eksplisit (hanya membersihkan workpath untuk cache key terkait)
python -m xoose_builder.cli build `
  --manifest "D:/KULIAH/KODINGAN/xoose-loveyou/temp/manifest.json" `
  --format onefile `
  --clean-build
```
