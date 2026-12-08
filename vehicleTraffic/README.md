# SURAMOVE AI Worker

Program Python yang menonton video CCTV, lalu:

1. **menghitung kendaraan** per jenis (`RODA_DUA`, `RODA_EMPAT`, `TRUK_BUS`) yang masuk *zona hitung*,
2. **mendeteksi kendaraan lawan arah** (contraflow) di lajur yang sudah digambar, lengkap dengan foto bukti,
3. **mengirim hasilnya ke backend SURAMOVE** lewat AI Ingest API (`/api/v1/ai`).

Backend (Express + PostgreSQL) ada di repo `nevmock-academy/suramove-core-api`. Kontrak API: `docs/03-api-contract.md` §9 di Project SURAMOVE.

> Repo ini **public**. Jangan commit file `.env`, API key, password, atau URL/kredensial CCTV yang bukan untuk umum.

---

## Daftar isi

1. [Gambaran cara kerja](#1-gambaran-cara-kerja)
2. [Istilah](#2-istilah)
3. [Struktur folder](#3-struktur-folder)
4. [Persiapan (sekali saja)](#4-persiapan-sekali-saja)
5. [Menjalankan](#5-menjalankan)
6. [Menggambar zona & lajur](#6-menggambar-zona--lajur-edit_zonespy)
7. [Menambah kamera baru](#7-menambah-kamera-baru)
8. [Cara kerja kode (untuk yang mau mengubah)](#8-cara-kerja-kode-untuk-yang-mau-mengubah)
9. [Pindah dari versi lama](#9-pindah-dari-versi-lama-bandungmainpy)
10. [Masalah umum](#10-masalah-umum)
11. [Menjalankan test](#11-menjalankan-test)

---

## 1. Gambaran cara kerja

Setiap frame video melewati jalur yang sama (pola **pipeline**):

```
 Video CCTV                                                         Backend SURAMOVE
 (.m3u8/.mp4)                                                       (/api/v1/ai)
     │                                                                   ▲
     ▼                                                                   │
 ┌──────────────┐   ┌─────────────────┐   ┌────────────────────┐   ┌──────────┐
 │ StreamReader │──►│ VehicleDetector │──►│ ZoneCounter        │──►│ Reporter │
 │ baca frame   │   │ YOLO + ByteTrack│   │ ContraflowDetector │   │ kirim di │
 │ (video/)     │   │ (detection/)    │   │ (rules/)           │   │ belakang │
 └──────────────┘   └─────────────────┘   └────────────────────┘   │ layar    │
                                                    │              │(reporting/)
                                                    ▼              └──────────┘
                                          drawing.py → jendela (--show) / Live View di browser
```

- **`run_camera.py`** menyiapkan semua komponen lalu menjalankan loop: *baca frame → olah → tampilkan*.
- **`suramove/pipeline.py`** (`CameraPipeline`) berisi apa yang dilakukan pada **satu** frame.
- **Reporter** mengirim data di thread terpisah, jadi video tidak pernah menunggu internet. Jika backend mati, data disimpan dulu di antrean lokal lalu dikirim ulang otomatis.

Yang dikirim ke backend:

| Data | Endpoint | Kapan |
|---|---|---|
| Jumlah kendaraan per bucket 5 menit per jenis | `POST /api/v1/ai/ingest/traffic-counts` | tiap 30 detik (nilai **kumulatif**, backend menimpa) |
| Pelanggaran lawan arah + foto `.jpg` | `POST /api/v1/ai/ingest/violations` | segera saat terdeteksi |
| Heartbeat ("kamera ini masih diproses") | `POST /api/v1/ai/ingest/heartbeat` | tiap 60 detik |

---

## 2. Istilah

| Istilah | Arti |
|---|---|
| **Backend** | Server SURAMOVE (Express + PostgreSQL). Di dokumen Project kadang disebut *Core*. |
| **Kode CCTV** (`code`) | Nama unik kamera di backend, mis. `BUNDARAN GLADAG` atau kamera uji `DEV-PAHLAWAN`. Harus **sama persis** di file kamera dan di backend. |
| **File kamera** | `cameras/<nama>.json`: kode CCTV, URL video, dan `aiConfig` (zona & lajur). |
| **Frame** | Satu gambar dari video. Semua frame diubah ke ukuran 1280×720 sebelum diolah. |
| **Deteksi** | Model YOLO menemukan kotak kendaraan di satu frame. |
| **Tracking / Track ID** | ByteTrack memberi nomor yang sama untuk kendaraan yang sama dari frame ke frame, jadi satu kendaraan tidak dihitung dua kali. |
| **Titik bawah-tengah** | Titik di tengah sisi bawah kotak kendaraan (posisi roda). Dipakai untuk cek zona dan arah gerak. |
| **Zona hitung** (`countZone`) | Polygon di layar. Kendaraan dihitung **sekali** saat pertama masuk zona ini. |
| **Lajur** (`lanes`) | Polygon + **panah arah seharusnya**. Hanya lajur yang digambar yang dicek lawan arahnya. |
| **Lawan arah** (contraflow) | Kendaraan bergerak berlawanan dengan panah lajurnya (selisih sudut ≥ 135°, cukup jauh, cukup lama). |
| **Bucket** | Slot waktu tetap 5 menit (UTC), mis. 10:00–10:05. Hitungan dikelompokkan per bucket. |
| **Nilai kumulatif** | Yang dikirim adalah *total sejauh ini* dalam bucket, bukan tambahan. Aman dikirim ulang. |
| **Heartbeat** | Kabar berkala ke backend bahwa kamera ini masih diproses AI. |
| **Antrean kirim** | File SQLite `suramove_send_queue.sqlite3`. Data menunggu di sini sampai berhasil terkirim. |
| **API key** | Kunci rahasia di header `x-api-key`. Nilainya harus sama dengan `AI_API_KEY` di `.env` backend. |
| **Live view** | Video beranotasi yang ditayangkan ke browser lewat WebSocket (untuk demo). |
| **Backend tiruan** | `tools/mock_backend.py`: server kecil yang meniru AI Ingest API, untuk mencoba tanpa backend asli. |

---

## 3. Struktur folder

```
vehicleTraffic/
├── README.md                ← panduan ini
├── requirements.txt         ← daftar paket Python
├── .env.example             ← contoh pengaturan (salin jadi .env)
├── run_camera.py            ← ▶ JALANKAN AI untuk 1 kamera
├── edit_zones.py            ← ▶ GAMBAR zona hitung & lajur di atas video
├── cameras/                 ← satu file JSON per kamera
│   ├── bandung-pahlawan.json    kamera uji ATCS Bandung (DEV-PAHLAWAN)
│   └── bali-diponegoro.json     kamera uji Bali (stream belum tersedia)
├── models/                  ← bobot model YOLO (yolo11n.pt dipakai bawaan)
├── suramove/                ← kode utama (paket Python)
│   ├── pipeline.py              merangkai semua langkah untuk 1 frame
│   ├── camera_config.py         baca & simpan file kamera
│   ├── settings.py              baca .env (alamat backend, API key, ...)
│   ├── drawing.py               menggambar kotak, zona, panah, angka di frame
│   ├── video/                   ① INPUT & OUTPUT VIDEO
│   │   ├── stream_reader.py         baca stream/file, sambung ulang otomatis jika putus
│   │   └── live_view.py             tayangkan video beranotasi ke browser
│   ├── detection/               ② DETEKSI
│   │   ├── vehicle.py               data Vehicle + peta kelas COCO → jenis kendaraan
│   │   └── vehicle_detector.py      YOLO + ByteTrack
│   ├── rules/                   ③ ATURAN
│   │   ├── zone_counter.py          hitung kendaraan masuk zona
│   │   ├── contraflow.py            deteksi lawan arah per lajur
│   │   └── geometry.py              titik di dalam polygon, titik tengah
│   └── reporting/               ④ KIRIM KE BACKEND
│       ├── reporter.py              Reporter: pintu masuk pengiriman (thread latar belakang)
│       ├── bucket_counter.py        kelompokkan hitungan per bucket 5 menit
│       ├── send_queue.py            antrean kirim lokal (SQLite)
│       └── api_client.py            HTTP ke /api/v1/ai (+ x-api-key)
├── tools/
│   ├── mock_backend.py          backend tiruan untuk mencoba tanpa backend asli
│   ├── import_zones.py          pindahkan zones.json versi lama ke file kamera
│   └── live_view.html           halaman untuk menonton live view
└── tests/                   ← test otomatis (tanpa GPU, tanpa internet)
```

File yang dibuat saat program jalan (tidak di-commit): `.env`, `suramove_send_queue.sqlite3*`, `mock_backend_uploads/`.

---

## 4. Persiapan (sekali saja)

### 4.1 Pasang software

| Software | Untuk apa | Cara pasang |
|---|---|---|
| **Python 3.12** | menjalankan program | macOS: `brew install python@3.12` · Ubuntu: `sudo apt install python3.12 python3.12-venv` · Windows: installer dari python.org (centang *Add python.exe to PATH*) |
| **Git** | mengambil kode | macOS: `xcode-select --install` · Ubuntu: `sudo apt install git` · Windows: git-scm.com |
| **ffmpeg** | live view di browser (opsional) | macOS: `brew install ffmpeg` · Ubuntu: `sudo apt install ffmpeg` · Windows: ffmpeg.org, lalu tambahkan ke PATH |
| GPU NVIDIA + driver | lebih cepat (opsional) | tanpa GPU, model jalan di CPU — cukup untuk 1 kamera uji |

Cek: `python3.12 --version` (Windows: `py -3.12 --version`) dan `ffmpeg -version`.

### 4.2 Ambil kode

```bash
git clone https://github.com/nevmock/rnd_computer_vision.git
cd rnd_computer_vision
git checkout dev
cd vehicleTraffic
```

Semua perintah di panduan ini dijalankan dari folder **`vehicleTraffic`**.

### 4.3 Buat virtual environment (venv)

Venv = folder berisi paket Python khusus proyek ini, supaya tidak bercampur dengan proyek lain.

```bash
# macOS / Linux
python3.12 -m venv .venv
source .venv/bin/activate

# Windows (PowerShell)
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
```

Jika berhasil, awal baris terminal berubah menjadi `(.venv)`. **Aktifkan venv setiap kali membuka terminal baru** (baris `source ...` / `Activate.ps1` saja).

### 4.4 Pasang paket Python

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

Unduhan `torch` cukup besar (di Linux bisa beberapa GB), jadi tunggu sampai selesai.

### 4.5 Pastikan semuanya beres

```bash
python -m unittest discover -s tests
```

Harus berakhir dengan `OK`. Test tidak butuh GPU, internet, atau backend.

### 4.6 Buat file `.env`

```bash
cp .env.example .env          # Windows: copy .env.example .env
```

Isinya diatur di langkah 5 sesuai skenario. Jika `.env` kosong, program tetap jalan tetapi **tidak mengirim data** (cocok untuk sekadar melihat deteksi).

---

## 5. Menjalankan

Pilih salah satu skenario. Mulailah dari **5A** jika baru pertama kali.

### 5A. Coba tanpa backend (backend tiruan)

**Terminal 1** — jalankan backend tiruan:
```bash
source .venv/bin/activate
python tools/mock_backend.py
```
Muncul: `[mock-backend] jalan di http://127.0.0.1:3001  api-key=dev-key ...`

**Isi `.env`:**
```
SURAMOVE_API_URL=http://localhost:3001
SURAMOVE_API_KEY=dev-key
```

**Terminal 2** — jalankan AI:
```bash
source .venv/bin/activate
python run_camera.py bandung-pahlawan --show
```

**Cek hasil:**
- Jendela video muncul: kotak hijau = kendaraan, kotak merah = lawan arah, angka `COUNT` dan `CONTRA` di kiri atas.
- Buka `http://localhost:3001/mock/state` di browser: `traffic` terisi setelah ±30 detik, `heartbeats` berisi `DEV-PAHLAWAN`.
- Foto bukti lawan arah tersimpan di folder `mock_backend_uploads/`.

Berhenti: tekan **Q** atau **ESC** di jendela video, atau **Ctrl+C** di terminal 2. Program mengirim sisa data dulu sebelum keluar.

### 5B. Dengan backend lokal (repo `suramove-core-api`)

1. Di repo backend: jalankan `npm run dev` (port 3001). Pastikan kamera uji sudah ada: `node prisma/seed_dev_ai.js`.
2. Hentikan backend tiruan (5A) jika masih jalan — keduanya memakai port 3001.
3. Isi `.env` di sini:
   ```
   SURAMOVE_API_URL=http://localhost:3001
   SURAMOVE_API_KEY=<sama dengan AI_API_KEY di .env backend>
   ```
4. Cek koneksi & API key (harus menampilkan `DEV-PAHLAWAN`):
   ```bash
   curl -H "x-api-key: <API key>" "http://localhost:3001/api/v1/ai/cctvs?aiEnabled=true"
   ```
5. Jalankan:
   ```bash
   python run_camera.py bandung-pahlawan --show
   ```
6. Cek di Prisma Studio (repo backend):
   - `TrafficCount`: baris `DEV-PAHLAWAN` untuk bucket yang sedang berjalan. Waktu tercatat dalam **UTC** (WIB − 7). Setiap di-refresh, `count` naik tetapi jumlah baris tetap.
   - `Cctv` `DEV-PAHLAWAN`: `lastHeartbeatAt` terus diperbarui.
   - `Violation`: baris baru hanya jika ada kendaraan lawan arah; fotonya di folder `storage/violations/...` backend.

### 5C. Ke staging

Sama dengan 5B, tetapi `.env`:
```
SURAMOVE_API_URL=http://<IP VPS staging>
SURAMOVE_API_KEY=<AI_API_KEY staging — minta ke Kevin, tersimpan di GitHub Environment "staging">
```
Kamera uji harus sudah di-seed di staging (`docker compose exec be node prisma/seed_dev_ai.js` di VPS). Selama staging masih HTTP, API key terkirim tanpa enkripsi — pakai hanya untuk uji.

### 5D. Pakai file video sendiri

```bash
python run_camera.py bandung-pahlawan --source dataset/rekaman.mp4 --loop --show
```
Zona di file kamera digambar untuk kamera tertentu. Jika videonya dari kamera lain, gambar zona baru dulu (§6).

### Pilihan `run_camera.py`

| Pilihan | Fungsi |
|---|---|
| `python run_camera.py --list` | tampilkan daftar file kamera |
| `--show` | tampilkan jendela video (butuh layar; jangan dipakai di server) |
| `--source <url/file>` | ganti sumber video tanpa mengubah file kamera |
| `--loop` | putar ulang file video dari awal saat selesai |
| `--every 3` | olah 1 dari 3 frame — hemat CPU/GPU jika lambat |
| `--model models/yolov8n.pt` | ganti file model YOLO |
| `--no-live-view` | matikan live view WebSocket |

### Menonton lewat browser (live view)

Jika `ffmpeg` terpasang dan file kamera punya `liveViewPort`, saat `run_camera.py` jalan buka:
```
tools/live_view.html?port=8007
```
(klik dua kali file `tools/live_view.html`, lalu tambahkan `?port=8007` di address bar). Untuk worker di komputer lain: `live_view.html?host=<IP>&port=8007`.

### Arti tulisan di terminal

| Awalan | Arti |
|---|---|
| `[SURAMOVE] kirim ke ... sebagai CCTV ...` | pengiriman ke backend aktif |
| `[SURAMOVE] pengiriman ke backend NONAKTIF` | `.env` belum diisi — video tetap diproses, data tidak dikirim |
| `[MODEL] Memuat ...` | memuat model YOLO |
| `Kamera ... / Zona hitung / Lajur ...` | ringkasan isi file kamera |
| `[VIDEO] Terhubung` / `Gagal membuka stream, coba lagi` | status video; stream yang putus disambung ulang otomatis |
| `[CONTRA] id=.. lajur=.. jarak=..px sudut=..°` | kendaraan lawan arah terdeteksi (foto dikirim) |
| `Kirim ke backend gagal, dicoba ulang nanti` | backend mati / API key salah — data menunggu di antrean |
| `Backend menolak ...` | data ditolak (mis. kode CCTV tidak dikenal) — lihat §10 |
| `[STOP] ...` | program berhenti dan mengirim sisa data |

---

## 6. Menggambar zona & lajur (`edit_zones.py`)

```bash
python edit_zones.py bandung-pahlawan
python edit_zones.py bandung-pahlawan --source dataset/rekaman.mp4   # video lain
```

Klik jendela video dulu supaya tombol keyboard terbaca.

| Tombol | Fungsi |
|---|---|
| `1` | pilih **zona hitung** (aktif saat mulai) |
| `N` | tambah lajur baru → ketik nama (a–z, 0–9, `-`) → Enter |
| `2` … `9` | pilih lajur ke-1 … ke-8 |
| klik kiri | tambah titik polygon zona/lajur yang aktif |
| klik kanan | hapus titik terakhir |
| `D` | gambar panah arah lajur aktif: klik **ekor** lalu **kepala**, searah lalu lintas yang **benar** |
| `X` | hapus panah lajur aktif |
| `E` | ganti nama lajur aktif |
| `H` lalu `H` | hapus lajur aktif |
| `R` | hapus semua titik zona/lajur aktif |
| `SPASI` | pause / lanjut video |
| `S` | **simpan** ke `cameras/<nama>.json` |
| `L` | muat ulang dari file (batalkan perubahan yang belum disimpan) |
| `I` | sembunyikan / tampilkan bantuan |
| `ESC` | keluar (atau batal saat mengetik nama / menggambar panah) |

Langkah:
1. Tekan `1`, klik titik-titik zona hitung, lalu `S`.
2. Untuk tiap lajur yang mau dicek lawan arahnya: `N` → ketik nama → Enter → klik polygon lajur → `D` → klik ekor lalu kepala panah → `S`.
3. Jalankan ulang `run_camera.py`.

Editor menolak menyimpan jika zona/lajur kurang dari 3 titik, lajur belum punya panah, atau ada nama lajur kembar.

**Aturan menggambar:**
- **Zona hitung**: area yang pasti dilewati kendaraan sekali, di tempat kendaraan sudah terlihat utuh dan sedang bergerak. Jangan di tepi layar atau di antrean lampu merah (track ID sering berganti → hitung ganda).
- **Lajur**: hanya di ruas jalan lurus yang **semua** lalu lintas sahnya bergerak satu arah. Jangan di tengah simpang atau area belok — kendaraan yang berbelok sah bisa terdeteksi lawan arah.
- **Panah**: di Indonesia lalu lintas lajur kiri. Selalu cocokkan dengan menonton video ±1 menit.
- Ambang lawan arah bisa diubah per kamera di `aiConfig.contraflow`, mis. `{"min_distance_px": 60, "min_frames": 5, "max_angle_deg": 45}`.

---

## 7. Menambah kamera baru

1. Salin file contoh:
   ```bash
   cp cameras/bandung-pahlawan.json cameras/solo-bundaran-gladag.json
   ```
2. Ubah isinya:
   | Key | Isi |
   |---|---|
   | `code` | **sama persis** dengan `Cctv.code` di backend, mis. `BUNDARAN GLADAG` |
   | `name` | nama bebas untuk dibaca manusia |
   | `streamUrl` | URL video. CCTV Solo (web publik Dishub): `https://ccroom-dishub.surakarta.go.id/stream/<NAMA>/playlist.m3u8` (spasi ditulis `%20`) |
   | `liveViewPort` | port live view yang belum dipakai kamera lain (8007, 8008, ...), atau `null` |
   | `aiConfig.countZone`, `aiConfig.lanes` | kosongkan (`[]`), lalu gambar di langkah 4 |
3. Pastikan CCTV itu ada di backend dan `aiEnabled = true` (lewat Prisma Studio / seeder).
4. Gambar zona: `python edit_zones.py solo-bundaran-gladag`.
5. Jalankan: `python run_camera.py solo-bundaran-gladag --show`.

> Kamera Solo: sebelum commit, kosongkan `streamUrl` (repo public) dan berikan URL lewat `--source` saat menjalankan.

---

## 8. Cara kerja kode (untuk yang mau mengubah)

Prinsip yang dipakai:
- **Satu file, satu tugas.** Lihat tabel di bawah untuk tahu file mana yang diubah.
- **Pipeline.** `CameraPipeline.process(frame)` menjalankan langkah yang sama untuk setiap frame: deteksi → aturan → laporan → gambar.
- **Komponen bisa diganti tiruan.** Pipeline menerima `detector` dan `reporter` dari luar, sehingga test memakai detector palsu (tanpa YOLO) dan backend tiruan (tanpa server asli).
- **Pengiriman tidak memblokir video.** `Reporter` bekerja di thread sendiri dan menyimpan data di antrean SQLite dulu.

| Mau mengubah ... | Buka file |
|---|---|
| model / ambang deteksi YOLO (`conf`, `iou`) | `suramove/detection/vehicle_detector.py` |
| peta kelas COCO → jenis kendaraan | `suramove/detection/vehicle.py` |
| cara menghitung kendaraan | `suramove/rules/zone_counter.py` |
| logika lawan arah & ambang bawaan | `suramove/rules/contraflow.py` (`ContraflowConfig`) |
| tampilan kotak / warna / teks di video | `suramove/drawing.py` |
| urutan langkah per frame | `suramove/pipeline.py` |
| endpoint / format data ke backend | `suramove/reporting/api_client.py`, `reporter.py` |
| jeda kirim ulang saat backend mati | `suramove/reporting/send_queue.py` (`retry_later`) |
| pilihan baris perintah | `run_camera.py` |

Alur satu frame (`suramove/pipeline.py`):
```python
vehicles = detector.detect(frame)                    # 1. kendaraan apa saja di frame ini?
for vehicle in vehicles:
    point = vehicle.bottom_center                    #    posisi roda
    if contraflow.update(vehicle.track_id, point, frame_index):   # 2a. lawan arah?
        reporter.report_violation(...)                             #     → foto + kirim
    if counter.update(vehicle.track_id, point, frame_index):      # 2b. baru masuk zona hitung?
        reporter.record_vehicle(vehicle.vehicle_type)              #     → tambah hitungan
draw(...)                                            # 3. gambar anotasi
```

Sebelum commit: jalankan test (§11). Jika menambah fitur, tambahkan test-nya juga.

---

## 9. Pindah dari versi lama (`Bandung/main.py`)

| Versi lama | Versi sekarang |
|---|---|
| `cd Bandung && python main.py` | `python run_camera.py bandung-pahlawan` |
| `cd Bali && python main.py` | `python run_camera.py bali-diponegoro --source <url>` |
| `python customzone.py Bandung` | `python edit_zones.py bandung-pahlawan` |
| `Bandung/zones.json` (`top`, `left`/`right`/`lanes`) | `cameras/bandung-pahlawan.json` → `aiConfig` (`countZone`, `lanes`) |
| `Bandung/ws.py` (WebSocket port di kode) | `suramove/video/live_view.py` (port = `liveViewPort` di file kamera) |
| `db_writer.py` (PostgreSQL lokal `vehicle_traffic`) | **dihapus** — data hanya dikirim ke backend (keputusan `08` #17) |
| paket `solomove` | paket `suramove` (dipecah per tugas, lihat §3) |
| env `SOLOMOVE_CORE_URL` / `SOLOMOVE_API_KEY` / `SOLOMOVE_CCTV_CODE` | `SURAMOVE_API_URL` / `SURAMOVE_API_KEY` di `.env`; kode CCTV di file kamera |
| env `VIDEO_SOURCE` | `--source` |
| `solomove_outbox.sqlite3` | `suramove_send_queue.sqlite3` |
| `tools/mock_core.py` | `tools/mock_backend.py` |
| `yolo11n.pt` di root | `models/yolo11n.pt` |

**Punya `Bandung/zones.json` lokal yang belum di-commit** (mis. lajur Pahlawan yang baru digambar)? Lakukan ini **sebelum** `git pull`:
```bash
cp Bandung/zones.json ~/zones-pahlawan.json     # simpan salinan
git checkout -- Bandung/zones.json               # kembalikan file supaya pull tidak bentrok
git pull
python tools/import_zones.py ~/zones-pahlawan.json bandung-pahlawan
```

---

## 10. Masalah umum

| Gejala | Penyebab & solusi |
|---|---|
| `pengiriman ke backend NONAKTIF (Env belum diisi ...)` | `.env` belum ada / kosong. Ikuti §4.6 dan isi sesuai §5. |
| `Kirim ke backend gagal ... HTTP 401` | API key berbeda dengan `AI_API_KEY` backend. Samakan, lalu jalankan ulang. |
| `Kirim ke backend gagal ... Connection refused` | backend belum jalan / alamat salah. Cek `SURAMOVE_API_URL` dan buka alamatnya di browser. |
| `Backend menolak ... cctvCode tidak dikenal` | `code` di file kamera tidak ada di backend. Samakan dengan `Cctv.code` atau jalankan seeder (`seed_dev_ai.js` untuk `DEV-PAHLAWAN`). |
| `[VIDEO] Gagal membuka stream, coba lagi ...` terus | URL stream mati. Coba buka di VLC; pakai `--source` dengan URL/file lain. |
| `File kamera tidak ditemukan` | nama salah; lihat `python run_camera.py --list`. |
| `ModuleNotFoundError: No module named 'ultralytics'` (atau paket lain) | venv belum aktif atau paket belum terpasang. Jalankan `source .venv/bin/activate`, lalu `pip install -r requirements.txt`. |
| `[LIVE] ffmpeg tidak ditemukan` | pasang ffmpeg (§4.1) atau isi `FFMPEG_PATH` di `.env`. Pilihan `--show` tetap bisa dipakai. |
| `[LIVE] Port ... tidak bisa dipakai` | port dipakai program lain / kamera lain. Ubah `liveViewPort` di file kamera. |
| `Address already in use` saat menjalankan `mock_backend.py` | port 3001 dipakai backend asli. Matikan salah satu, atau `python tools/mock_backend.py --port 3002` (ubah `.env` juga). |
| Jendela `--show` tidak muncul (di server/SSH) | server tidak punya layar. Jalankan tanpa `--show`, tonton lewat live view. |
| Video tersendat / CPU 100% | pakai `--every 2` atau `--every 3`; gunakan komputer dengan GPU NVIDIA. |
| Satu kendaraan terhitung 2 kali | zona hitung terlalu dekat antrean/tepi layar (track ID berganti). Gambar ulang zona (§6). |
| Kendaraan berbelok dianggap lawan arah | lajur menutupi area simpang/belok. Persempit lajur ke ruas lurus saja (§6). |
| Antrean kirim penuh data `failed` | lihat isinya: `python -c "import sqlite3; print(sqlite3.connect('suramove_send_queue.sqlite3').execute('select kind, failed, last_error from send_queue').fetchall())"` |

---

## 11. Menjalankan test

```bash
python -m unittest discover -s tests -v
```

| File test | Yang dicek |
|---|---|
| `test_contraflow.py` | logika lawan arah (arah benar, berbelok, diam, lajur miring, ...) |
| `test_pipeline.py` | zona hitung, pipeline dengan detector palsu, pipeline → backend tiruan, parsing hasil YOLO |
| `test_reporting.py` | bucket 5 menit, antrean kirim, klien API, backend mati lalu hidup lagi |
| `test_edit_zones.py` | file kamera, editor zona (tanpa jendela), impor zones.json lama |
| `test_video.py` | baca file video, sambung ulang stream, live view (butuh ffmpeg) |
| `test_run_camera.py` | `run_camera.py` dari awal sampai akhir dengan YOLO palsu |
