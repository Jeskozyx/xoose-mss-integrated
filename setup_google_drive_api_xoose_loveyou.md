# Setup Google Drive API — Xoose–LoveYou

**Panduan Lengkap Tahap 1 s.d. Selesai: Google Cloud Console (OAuth 2.0), Solusi Error 403, Konfigurasi Laravel, Route Proxy Galeri, Uji Koneksi, & Prompt AI IDE**

## Ringkasan Parameter Proyek

| Parameter | Nilai Aktual |
| :--- | :--- |
| **Nama Aplikasi Google Cloud** | `xoose-mss` |
| **Akun Pemilik Drive** | `tamcanum18@gmail.com` *(Kuota gratis 15 GB ≈ ±262.000 gambar WEBP @60 KB)* |
| **Link Folder Google Drive** | [https://drive.google.com/drive/folders/191usRAvs5h4tcwk9Attv8gnrJ-Uz8Zk4?usp=sharing](https://drive.google.com/drive/folders/191usRAvs5h4tcwk9Attv8gnrJ-Uz8Zk4?usp=sharing) |
| **Root Folder ID (Siap Pakai)** | `191usRAvs5h4tcwk9Attv8gnrJ-Uz8Zk4` |
| **Metode Autentikasi** | OAuth 2.0 (*Refresh Token* di server Laravel — pakai Laravel `Http` Client bawaan, tanpa `google/apiclient`) |
| **Direktori Proyek** | Laravel Xoose: `D:\laragon\www\xoose` \| Integrasi: `D:\KULIAH KODINGAN\xoose-loveyou` |

---

## Arsitektur Singkat (Google Drive + Supabase)

File gambar `.webp` diunggah oleh server **Laravel Xoose** ke **Google Drive (15 GB)** dalam struktur subfolder otomatis `Root / KodePerangkat / YYYY-MM-DD`, sedangkan database Supabase (500 MB) hanya menyimpan metadata ringan beserta `gdrive_file_id`. Tidak ada kredensial Google Drive yang ditanamkan di dalam file `.exe` LoveYou.

```text
LoveYou Agent (SyncService)
   │  POST /api/v1/agent/screenshots (file .webp + metadata)
   ▼
Xoose Laravel Backend (D:\laragon\www\xoose)
   ├──► Google Drive API v3 (OAuth 2.0) ──► Folder 191usRAvs5h4tcwk9Attv8gnrJ-Uz8Zk4
   │                                         └── <DEVICE_CODE> / <YYYY-MM-DD> / *.webp
   ├──► Supabase Database (hasil_ss)    ──► Simpan metadata + gdrive_file_id (ringan)
   └──► Route Proxy Galeri (/remote/media/gdrive/{fileId}) ──► Tampil mulus di Dashboard
```

> **Solusi Kendala `Error 403: access_denied` & Tombol `Publish app` Abu-Abu:** Pesan error muncul karena status aplikasi masih **Testing** dan data di halaman **Branding** belum lengkap. Selesaikan **Langkah 1.2 dan 1.3** di bawah ini sebelum masuk kembali ke OAuth Playground.

---

## Tahap 1: Konfigurasi Google Cloud Console

Buka `console.cloud.google.com` menggunakan akun `tamcanum18@gmail.com` dan pastikan proyek `xoose-mss` aktif di bagian atas.

### 1.1 Aktifkan Google Drive API
1. Masuk ke menu **APIs & Services → Library**.
2. Cari **Google Drive API**, buka halamannya, lalu klik **Enable** *(lewati jika sudah aktif)*.

### 1.2 Lengkapi Halaman Branding (Membuka Kunci Tombol Publish)
1. Buka menu **Google Auth Platform → Branding** *(atau klik tautan **Branding page** di bawah tombol Publish app)*.
2. Isi 3 kolom wajib berikut:
   * **App name:** `xoose-mss`
   * **User support email:** pilih `tamcanum18@gmail.com`
   * **Developer contact information (Email addresses):** `tamcanum18@gmail.com`
3. Logo, homepage, dan privacy policy **boleh dikosongkan**.
4. Klik **Save**.

### 1.3 Ubah Status ke Production (Agar Token Tidak Mati Tiap 7 Hari)
1. Buka menu **Google Auth Platform → Audience**.
2. Pastikan **User type** adalah **External**.
3. Sekarang tombol **Publish app** sudah aktif. Klik **Publish app**, lalu klik **Confirm**.
4. Jika muncul opsi verifikasi Google (*Submit for verification*), **biarkan saja** (tidak perlu diajukan karena dipakai untuk akun pribadi).

*(Alternatif sementara jika ingin tetap di mode Testing: tambahkan `tamcanum18@gmail.com` di bagian **Test users → + Add users → Save**, tetapi `refresh_token` hanya bertahan 7 hari).*

### 1.4 Buat OAuth Client ID & Redirect URI
1. Buka menu **Google Auth Platform → Clients** (atau **APIs & Services → Credentials**).
2. Klik **+ Create Client** / **Create Credentials → OAuth client ID**.
3. Pilih **Application type:** `Web application`.
4. Isi **Name:** `Xoose Laravel Backend`.
5. Pada **Authorized redirect URIs**, klik **+ Add URI** dan masukkan:
   ```text
   https://developers.google.com/oauthplayground
   ```
6. Klik **Create**, lalu simpan **Client ID** dan **Client Secret**.

---

## Tahap 2: Ambil Refresh Token di OAuth 2.0 Playground (Sekali Saja)

1. Buka `developers.google.com/oauthplayground`.
2. Klik ikon **Pengaturan (gerigi)** di pojok kanan atas:
   * Centang **Use your own OAuth credentials**.
   * Isi **OAuth Client ID** dan **OAuth Client Secret** dari Langkah 1.4.
   * Klik **Close**.
3. Di panel kiri (**Step 1 — Select & authorize APIs**):
   * Cari **Drive API v3**, lalu centang scope:
     ```text
     https://www.googleapis.com/auth/drive
     ```
   * Klik **Authorize APIs**.
4. Login menggunakan **`tamcanum18@gmail.com`**.
5. Saat muncul peringatan *"Google belum memverifikasi aplikasi ini"*:
   * Klik **Lanjutan (Advanced)** di pojok kiri bawah.
   * Klik **Buka xoose-mss (tidak aman)** / *Go to xoose-mss (unsafe)*.
   * Centang izin Drive lalu klik **Lanjutkan (Continue)**.
6. Pada **Step 2**, klik tombol **Exchange authorization code for tokens**.
7. Salin nilai **`refresh_token`** di kotak respons sebelah kanan (awalan `1//0...`).

---

## Tahap 3: Konfigurasi Laravel Xoose (`D:\laragon\www\xoose`)

### 3.1 Tambahkan ke File `.env`
Buka `D:\laragon\www\xoose\.env` lalu tambahkan baris berikut (Folder ID kamu sudah terisi langsung):

```env
# Google Drive API Storage (Xoose-LoveYou)
GOOGLE_DRIVE_CLIENT_ID=[ISI_CLIENT_ID_DARI_TAHAP_1]
GOOGLE_DRIVE_CLIENT_SECRET=[ISI_CLIENT_SECRET_DARI_TAHAP_1]
GOOGLE_DRIVE_REFRESH_TOKEN=[ISI_REFRESH_TOKEN_DARI_TAHAP_2]
GOOGLE_DRIVE_ROOT_FOLDER_ID=191usRAvs5h4tcwk9Attv8gnrJ-Uz8Zk4
```

### 3.2 Daftarkan di `config/services.php`
Tambahkan entri berikut di dalam array `return [...]` pada `D:\laragon\www\xoose\config\services.php`:

```php
'google_drive' => [
    'client_id' => env('GOOGLE_DRIVE_CLIENT_ID'),
    'client_secret' => env('GOOGLE_DRIVE_CLIENT_SECRET'),
    'refresh_token' => env('GOOGLE_DRIVE_REFRESH_TOKEN'),
    'root_folder_id' => env('GOOGLE_DRIVE_ROOT_FOLDER_ID'),
],
```

---

## Tahap 4: Buat Service `GoogleDriveStorageService.php`

Buat file baru di `D:\laragon\www\xoose\app\Services\Storage\GoogleDriveStorageService.php`:

```php
<?php

namespace App\Services\Storage;

use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;
use RuntimeException;

class GoogleDriveStorageService
{
    private const TOKEN_URL = 'https://oauth2.googleapis.com/token';
    private const FILES_URL = 'https://www.googleapis.com/drive/v3/files';
    private const UPLOAD_URL = 'https://www.googleapis.com/upload/drive/v3/files';

    public function getAccessToken(bool $forceRefresh = false): string
    {
        if ($forceRefresh) {
            Cache::forget('xoose_gdrive_access_token');
        }

        return Cache::remember('xoose_gdrive_access_token', now()->addMinutes(50), function () {
            $response = Http::asForm()->timeout(20)->post(self::TOKEN_URL, [
                'client_id' => config('services.google_drive.client_id'),
                'client_secret' => config('services.google_drive.client_secret'),
                'refresh_token' => config('services.google_drive.refresh_token'),
                'grant_type' => 'refresh_token',
            ]);

            if ($response->failed() || !$response->json('access_token')) {
                throw new RuntimeException('Gagal refresh token Google Drive: ' . $response->body());
            }

            return $response->json('access_token');
        });
    }

    public function findOrCreateFolder(string $folderName, string $parentId): string
    {
        $safeName = trim(preg_replace('/[^A-Za-z0-9._-]/', '_', $folderName)) ?: 'unknown';
        $cacheKey = 'xoose_gdrive_folder_' . md5($parentId . '|' . $safeName);

        return Cache::remember($cacheKey, now()->addHours(12), function () use ($safeName, $parentId) {
            $token = $this->getAccessToken();
            $escapedName = str_replace("'", "\\'", $safeName);

            $search = Http::withToken($token)->timeout(20)->get(self::FILES_URL, [
                'q' => "mimeType='application/vnd.google-apps.folder' and name='{$escapedName}' and '{$parentId}' in parents and trashed=false",
                'fields' => 'files(id, name)',
                'pageSize' => 1,
            ]);

            if ($search->successful() && !empty($search->json('files'))) {
                return $search->json('files.0.id');
            }

            $create = Http::withToken($token)->timeout(20)->post(self::FILES_URL . '?fields=id', [
                'name' => $safeName,
                'mimeType' => 'application/vnd.google-apps.folder',
                'parents' => [$parentId],
            ]);

            if ($create->failed() || !$create->json('id')) {
                throw new RuntimeException('Gagal membuat folder Google Drive: ' . $create->body());
            }

            return $create->json('id');
        });
    }

    public function uploadScreenshot(
        string $binaryContent,
        string $fileName,
        string $deviceCode,
        string $mimeType = 'image/webp'
    ): array {
        $rootFolderId = config('services.google_drive.root_folder_id');
        if (!$rootFolderId) {
            throw new RuntimeException('GOOGLE_DRIVE_ROOT_FOLDER_ID belum diatur di .env');
        }

        $deviceFolderId = $this->findOrCreateFolder($deviceCode, $rootFolderId);
        $dateFolderId = $this->findOrCreateFolder(now()->format('Y-m-d'), $deviceFolderId);

        $boundary = 'xoose_boundary_' . bin2hex(random_bytes(8));
        $metadata = json_encode([
            'name' => $fileName,
            'parents' => [$dateFolderId],
        ], JSON_UNESCAPED_SLASHES);

        $body = "--{$boundary}\r\n"
            . "Content-Type: application/json; charset=UTF-8\r\n\r\n"
            . "{$metadata}\r\n"
            . "--{$boundary}\r\n"
            . "Content-Type: {$mimeType}\r\n\r\n"
            . "{$binaryContent}\r\n"
            . "--{$boundary}--";

        $response = Http::withToken($this->getAccessToken())
            ->retry(2, 500, throw: false)
            ->timeout(30)
            ->withBody($body, "multipart/related; boundary={$boundary}")
            ->post(self::UPLOAD_URL . '?uploadType=multipart&fields=id,name,size,mimeType');

        if ($response->status() === 401) {
            $response = Http::withToken($this->getAccessToken(true))
                ->timeout(30)
                ->withBody($body, "multipart/related; boundary={$boundary}")
                ->post(self::UPLOAD_URL . '?uploadType=multipart&fields=id,name,size,mimeType');
        }

        if ($response->failed() || !$response->json('id')) {
            throw new RuntimeException('Gagal upload screenshot ke Google Drive: ' . $response->body());
        }

        return [
            'provider' => 'gdrive',
            'file_id' => $response->json('id'),
            'name' => $response->json('name'),
            'size' => (int) $response->json('size'),
            'mime_type' => $response->json('mimeType'),
            'folder_id' => $dateFolderId,
        ];
    }

    public function downloadFile(string $fileId): array
    {
        $response = Http::withToken($this->getAccessToken())
            ->timeout(30)
            ->get(self::FILES_URL . "/{$fileId}", ['alt' => 'media']);

        if ($response->failed()) {
            throw new RuntimeException('Gagal mengambil file Google Drive: HTTP ' . $response->status());
        }

        return [
            'content' => $response->body(),
            'mime_type' => $response->header('Content-Type') ?: 'image/webp',
        ];
    }

    public function deleteFile(string $fileId): bool
    {
        $response = Http::withToken($this->getAccessToken())
            ->timeout(20)
            ->delete(self::FILES_URL . "/{$fileId}");

        return $response->successful() || $response->status() === 404;
    }
}
```

---

## Tahap 5: Route Proxy Galeri & Metadata

Tambahkan route proxy terautentikasi berikut pada `D:\laragon\www\xoose\routes\web.php`:

```php
use App\Services\Storage\GoogleDriveStorageService;

Route::middleware('auth')->group(function () {
    Route::get('/remote/media/gdrive/{fileId}', function (string $fileId, GoogleDriveStorageService $drive) {
        abort_unless(preg_match('/^[A-Za-z0-9_-]{10,128}$/', $fileId), 400);

        $file = $drive->downloadFile($fileId);

        return response($file['content'], 200)
            ->header('Content-Type', $file['mime_type'])
            ->header('Cache-Control', 'private, max-age=86400');
    })->name('remote.media.gdrive');
});
```

### Struktur Metadata yang Disimpan ke Database

| Field Metadata | Contoh Nilai | Kegunaan |
| :--- | :--- | :--- |
| `storage_provider` | `gdrive` | Membedakan gambar lama (`supabase`) dengan gambar baru (`gdrive`) |
| `gdrive_file_id` | `1AbCdEfGhIjKlMnOpQrStUvWxYz` | Referensi untuk route proxy dan penghapusan file |
| `image_url` | `/remote/media/gdrive/1AbCdEf...` | URL langsung untuk `<img src="...">` di galeri Xoose |
| `device_id` / `source` | `LAPTOP-USER-01` / `browser_tab` | Pengelompokan folder Drive & filter galeri |

---

## Tahap 6: Pengujian Koneksi & Troubleshooting

Jalankan perintah berikut di terminal:

```bash
cd "D:\laragon\www\xoose"
php artisan config:clear
php artisan cache:clear
php artisan tinker
```

Di dalam Tinker, jalankan:

```php
$drive = app(\App\Services\Storage\GoogleDriveStorageService::class);
$drive->uploadScreenshot('tes upload dari xoose', 'test-koneksi.txt', 'TEST-DEVICE-01', 'text/plain');
```

Jika berhasil, cek link folder Google Drive kamu—akan muncul subfolder `TEST-DEVICE-01 / YYYY-MM-DD / test-koneksi.txt`.

### Troubleshooting Cepat

| Kendala / Error | Penyebab | Solusi |
| :--- | :--- | :--- |
| `Error 403: access_denied` | Status masih *Testing* atau *Branding* belum diisi | Lengkapi menu **Branding**, lalu klik **Publish app** di menu **Audience**. |
| `invalid_grant` | Token dibuat saat mode *Testing* (> 7 hari) atau Secret salah | Pastikan status **In Production**, ulangi Tahap 2, lalu `php artisan config:clear`. |
| `404 File not found` | Akun login Playground berbeda dari pemilik folder | Ulangi Tahap 2 memakai `tamcanum18@gmail.com` atau share folder sebagai *Editor*. |
| `403 storageQuotaExceeded` | Menggunakan Service Account pada Gmail biasa atau 15 GB penuh | Gunakan OAuth 2.0 dan cek sisa kuota Google Drive. |
| `403/429 userRateLimitExceeded` | Upload serentak dari banyak perangkat | Pertahankan `retry(2, 500)` dan alihkan upload berat ke Laravel Queue (`database`). |

---

## Tahap 7: Prompt Siap Copy-Paste untuk AI IDE

Setelah uji Tinker di Tahap 6 sukses, masukkan prompt berikut ke AI IDE (Antigravity / T3 Code) untuk menyambungkannya secara penuh ke proyek Xoose–LoveYou:

```text
TUGAS: Integrasi Penyimpanan Screenshot Google Drive API v3 (OAuth 2.0) pada Xoose–LoveYou

Bertindak sebagai Senior Laravel & Python Engineer.
Kredensial Google Drive OAuth 2.0 dan GOOGLE_DRIVE_ROOT_FOLDER_ID=191usRAvs5h4tcwk9Attv8gnrJ-Uz8Zk4 sudah dikonfigurasi di D:\laragon\www\xoose\.env.

LOKASI PROYEK (WAJIB DIPATUHI):
1. Laravel Xoose: D:\laragon\www\xoose
2. LoveYou Source: D:\KULIAH KODINGAN\screenshotusingpy
3. Integration Root: D:\KULIAH KODINGAN\xoose-loveyou

YANG HARUS DIKERJAKAN:
1. Periksa kode aktual di D:\laragon\www\xoose terlebih dahulu (routes/api.php, routes/web.php, controller Agent API, galeri screenshot, dan model/tabel hasil_ss).
2. Pastikan App\Services\Storage\GoogleDriveStorageService.php dan config/services.php (key 'google_drive') sudah terpasang lengkap (getAccessToken, findOrCreateFolder per device & tanggal YYYY-MM-DD, uploadScreenshot, downloadFile, deleteFile).
3. Tambahkan atau perbarui endpoint API Agent (misal POST /api/v1/agent/screenshots dengan middleware autentikasi device eksisting) agar menerima file multipart .webp/.png + metadata (device_id, source, browser, rule_id, origin_domain, captured_at, image_checksum):
   - Unggah file biner ke Google Drive via GoogleDriveStorageService (JANGAN simpan kredensial Google Drive di EXE LoveYou).
   - Simpan metadata + storage_provider='gdrive' + gdrive_file_id + proxy URL ke database/Supabase tanpa menghapus dukungan gambar lama yang tersimpan di Supabase Storage.
4. Tambahkan route proxy terautentikasi GET /remote/media/gdrive/{fileId} pada routes/web.php dengan Cache-Control agar galeri dashboard Xoose menampilkan gambar dari Google Drive maupun gambar lama Supabase secara mulus.
5. Perbarui tombol hapus screenshot (dan tombol "Bersihkan Data" bila ada) agar ikut memanggil GoogleDriveStorageService::deleteFile() jika storage_provider='gdrive'.
6. Perbarui SyncService pada D:\KULIAH KODINGAN\screenshotusingpy agar dapat mengirim file screenshot ke endpoint API Laravel Xoose (dengan konfigurasi toggle backend/storage tanpa merusak mekanisme antrean offline-safe dan retry eksisting).
7. Buat PHPUnit/Pest feature test dengan Http::fake() untuk memverifikasi upload ke Google Drive, fallback token refresh 401, penyimpanan metadata, proxy media, dan penghapusan file.

ATURAN KERJA:
- Tampilkan daftar file yang akan dibuat/diubah sebelum mengedit.
- Jangan menimpa atau menghapus kredensial di .env.
- Jalankan automated test (php artisan test & pytest terkait) dan laporkan hasil aktualnya.
```