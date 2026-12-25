# Magnitara

[![Magnitara CI](https://github.com/Givaro-Ananta/Magnitara/actions/workflows/ci.yml/badge.svg)](https://github.com/Givaro-Ananta/Magnitara/actions/workflows/ci.yml)
![Release](https://img.shields.io/badge/release-v1.4.0-7a4b2a)
![Rust](https://img.shields.io/badge/Laravel%20Rust-0.3.0%20%7C%20Rust%201.100.1-b45309)
![PostGIS](https://img.shields.io/badge/PostGIS-16--3.4-5d371d)
![Frontend](https://img.shields.io/badge/Dashboard-React%2019%20%2B%20MapLibre%20GL-261c15)

Platform pemantauan katalog gempa bumi tercatat dan klasifikasi wilayah geospasial untuk kawasan Nusantara (lintang `-12°` sampai `8°`, bujur `94°` sampai `142°`, `M >= 4,5`), berbasis data publik **USGS FDSN / GeoJSON Feed**, lapisan peta vektor publik **Natural Earth 1:10m (Public Domain)**, klasifikasi spasial backend lokal (**PostGIS** + poligon referensi beku **GADM v4.1 EPSG:4326**), API **Laravel Rust**, dan dashboard interaktif **MapLibre GL JS**.

> **Batas ruang lingkup:** Magnitara menampilkan gempa `M >= 4,5` yang tercatat di katalog USGS dalam kotak geografis Nusantara, termasuk kejadian lepas pantai dan negara tetangga. Aplikasi ini bukan sistem prediksi gempa, bukan peringatan dini tsunami, dan bukan informasi keselamatan. Jumlah kejadian tercatat tidak sama dengan tingkat bahaya.

![Dashboard Magnitara - Peta Sebaran Episenter Nusantara 2006-2026](docs/screenshots/dashboard-desktop-historis.png)

---

## Ringkasan Dataset & Klasifikasi Spasial

Seluruh angka di bawah ini berasal dari arsip beku yang diverifikasi pada `data/manifests/usgs_snapshot_v1.json`, `data/manifests/gadm41_reference_v1.json`, dan `data/curated/classification_audit_v1.json`.

- **Rentang arsip beku:** 1 Januari 2006 s.d. 15 Desember 2026, 16:17:11 UTC (`21` tahun, diunduh per partisi tahunan terverifikasi `/count` USGS; tahun 2026 bersifat parsial).
- **Jumlah kejadian valid:** `22.164` kejadian (`0` dikarantina, `0` duplikat, `0` nilai null pada 12 field kontrak; magnitudo maksimum `M 8,4`, `51` kejadian `M >= 7,0`).
- **Poligon referensi beku:** GADM v4.1 (`EPSG:4326`), `34` provinsi Indonesia (`ADM_1`) dan `11` negara tetangga yang beririsan dengan kotak pencarian (`AUS`, `BRN`, `CCK`, `CXR`, `MYS`, `PHL`, `PLW`, `PNG`, `SGP`, `THA`, `TLS`); `0` geometri tidak valid.
- **Aturan klasifikasi deterministik:** `ST_Covers` di backend dengan prioritas `Indonesia -> Negara tetangga -> urutan kode alfabetis`. Nama `place` USGS tidak dipakai sebagai penentu pulau. Paritas uji Python GDAL vs PostGIS menghasilkan `0` selisih dari `500` sampel acak.
- **Konservasi kategori (total 100% = `22.164`):**
  - **Lepas pantai:** `18.476` (`83,36%`)
  - **Daratan Indonesia (subtotal):** `3.148` (`14,20%`): Papua `1.088`, Sumatra `664`, Sulawesi `494`, Maluku `456`, Bali-Nusa Tenggara `272`, Jawa `157`, Kalimantan `17`
  - **Negara tetangga:** `540` (`2,44%`): Filipina `371`, Papua Nugini `132`, Timor Leste `25`, Malaysia `12`
  - **Tidak terpetakan:** `0` (`0,00%`)

---

## Arsitektur 11 Layanan

Diagram arsitektur berikut menjelaskan alur data dan 11 komponen utama pada platform Magnitara (didefinisikan di `docker-compose.yml` dengan profil `core`, `streaming`, `batch`, `observability`, dan `full`, total plafon `mem_limit` `5.920 MiB` atau `5,78 GiB`):

![Diagram Arsitektur Alur Data Magnitara](docs/diagrams/magnitara-architecture.png)

### Alur Proses

1. **Dataset (Sumber Data & Referensi Beku)**  
   Data katalog gempa bersumber dari data publik USGS yang diaudit checksum-nya: **USGS GeoJSON Feed (`4.5_day`)** untuk pembaruan berkala tiap 60 detik dan **USGS FDSN Archive (`2006-2026`, `22.164` kejadian)** sebagai arsip historis beku dengan cutoff `15 Desember 2026, 16:17:11 UTC`. Untuk tampilan peta publik dashboard digunakan vektor **Natural Earth 1:10m (Public Domain)**, sedangkan klasifikasi spasial di backend lokal memakai **Poligon GADM v4.1 (`EPSG:4326`)** berisi `34` provinsi Indonesia (`ADM_1`) serta `11` negara tetangga yang beririsan dengan kotak pencarian Nusantara (`-12°..8°`, `94°..142°`, non-komersial dan tidak diredistribusikan di repositori). Untuk pengujian stres dan revisi, arsip yang sudah dinormalisasi juga dibaca oleh producer replay terpisah.

2. **Ingest (Streaming, Batch & Isolasi Replay)**  
   Pada jalur streaming, `collector` (`Python 3.12`) memanggil feed USGS `4.5_day`, menyaring kotak pencarian dan `eventtype=earthquake`, memetakan 12 kolom inti, membuang fitur rusak ke topik karantina, mencatat status polling ke `public.feed_poll_state`, lalu mengirim pesan valid ke **Apache Kafka 3.9 (KRaft)** pada topik `magnitara.events.live`. Pada jalur batch, **Apache Airflow 2.10** mengorkestrasi backfill arsip berpartisi dengan retry terbatas dan pemeriksaan jumlah sumber. Data simulasi hanya boleh ditulis oleh `replay_producer.py` ke topik terpisah `magnitara.events.replay` dan diblokir keras jika mengarah ke topik produksi.

3. **Stream & ETL (Pemrosesan Terdistribusi Apache Spark 3.5)**  
   **PySpark Structured Streaming** mengonsumsi topik Kafka `live` atau `replay` secara terpisah, melakukan deduplikasi per micro-batch berbasis `payload_hash`, dan menyimpan offset di checkpoint agar restart tidak menggandakan data (`p95` ingest-ke-API terukur `3,06 detik` pada uji `1.000` event @ `10 event/detik`). Pada jalur batch, skrip modular `pipeline/batch`, `pipeline/geo`, dan job Spark menormalisasi 12 kolom kontrak, mempertahankan nilai `null` tanpa mengubahnya ke `0`, menandai kedalaman ekstrem (`< 0 km` atau `> 700 km`), serta mengekspor arsip Parquet terpartisi.

4. **Spatial Store (PostGIS 16 + 3.4 & Klasifikasi Deterministik)**  
   Seluruh kejadian masuk melalui fungsi upsert idempoten yang memisahkan riwayat append-only (`event_revisions`) dan status mutakhir (`events_current`). Aturan konflik selalu memenangkan `source_updated_at` terbaru sehingga revisi terlambat (*out-of-order*) tetap tercatat di riwayat tanpa menimpa status aktif. Klasifikasi wilayah P0 dijalankan deterministik dengan `ST_Covers` (prioritas Indonesia, lalu Negara tetangga, lalu urutan kode alfabetis; `0` selisih paritas dari `500` sampel GDAL vs PostGIS). Khusus episenter `Lepas pantai`, trigger dual-path menghitung jarak geodetik WGS84 (`ST_Distance`) terhadap `17.870` sub-poligon daratan Indonesia (`public.reference_idn_subdivided`) untuk fitur P1 pulau terdekat tanpa mengubah status laut. Data uji diisolasi penuh pada skema `replay.*` (`0` baris bocor ke `public.*`).

5. **Serving Layer (Laravel Rust API & Observabilitas Operasional)**  
   **Laravel Rust API (`laravel-rust = "=0.3.0"`, Axum + Tokio)** melayani endpoint publik read-only (`GET`) dengan query agregasi langsung berindeks pada PostGIS (`p95` terukur `8,01 ms` s.d. `52,86 ms` untuk agregasi dan `281,19 ms` untuk GeoJSON penuh pada dataset `22.164` baris, puncak memori `76,95–91,53 MiB / 256 MiB`). Pemisahan namespace diatur eksplisit lewat parameter `dataset=production` atau `dataset=replay`. Secara paralel, **Prometheus 2.55** melakukan scrape `/metrics` dari Collector (`:9101`) dan API (`:8080`) tiap 15 detik, lalu divisualisasikan di **Grafana 11.3** (`magnitara-ops-v1`) untuk memantau usia feed, kegagalan polling beruntun, karantina, dan laju permintaan API.

6. **Dashboard (Antarmuka Publik MapLibre GL JS)**  
   Frontend **React 19 + TypeScript + MapLibre GL JS** disajikan lewat Nginx (`:3000`) menggunakan basemap vektor mandiri dari **Natural Earth 1:10m (Public Domain)** tanpa kunci API eksternal. Seluruh komponen berbagi satu set filter tersinkron di URL: peta episenter dengan cluster netral dan pratinjau hover/klik, 4 kartu statistik, tabel peringkat daratan 10 kategori yang direkonsiliasi 100%, toggle terpisah `Pulau Terdekat (Laut)` dengan ambang jarak `<= 50/100/200 km`, distribusi magnitudo dan kedalaman, grafik garis tren dengan penanda `Saat ini` untuk tahun parsial 2026, laci detail + riwayat revisi berformat PUEBI, mode `Replay` berbanner `SIMULASI: bukan data produksi`, serta navigasi 4 tab mobile (`360px`).

| # | Layanan | Teknologi | Peran | Port Lokal |
|---|---|---|---|---|
| 1 | `collector` | Python 3.12 | Polling USGS GeoJSON feed `4.5_day` + metrik Prometheus | `9101` (internal) |
| 2 | `kafka` | Apache Kafka 3.9 (KRaft) | Broker event streaming (topik produksi, karantina, replay terpisah) | `9092` (internal) |
| 3 | `spark-master` | Apache Spark 3.5.4 | Koordinator klaster Spark lokal | `8081` |
| 4 | `spark-worker` | Apache Spark 3.5.4 | Eksekutor job batch & streaming (`2` core, `1024m`) | - |
| 5 | `streaming-job` | PySpark Structured Streaming | Konsumsi Kafka, klasifikasi PostGIS, upsert idempoten | - |
| 6 | `airflow` | Apache Airflow 2.10.4 (standalone) | Orkestrasi backfill historis & rekonsiliasi | `8088` |
| 7 | `postgis` | PostgreSQL 16 + PostGIS 3.4 | Gudang spasial (`public` produksi & `replay` simulasi) | `5432` |
| 8 | `api` | **Laravel Rust (`laravel-rust = "=0.3.0"`)** | REST API read-only (Axum + Tokio + PostgreSQL) + `/metrics` | `8080` |
| 9 | `dashboard` | React 19 + TypeScript + Vite + MapLibre GL JS | Antarmuka web publik read-only (Nginx di produksi) | `3000` |
| 10 | `prometheus` | Prometheus 2.55.1 | Pengumpulan metrik API & collector | `9090` |
| 11 | `grafana` | Grafana 11.3.1 | Dashboard pemantauan operasional (`magnitara-ops-v1`) | `3001` |

---

## Fitur Dashboard

- **Peta Sebaran Episenter & Grid Sparsity `2°` vs `4°` (MapLibre GL JS):** basemap vektor mandiri dari **Natural Earth 1:10m (Public Domain)** dan garis lintang/bujur 4° (tanpa kunci API pihak ketiga), lingkaran cluster netral, pratinjau hover/klik untuk cluster, titik tunggal, poligon wilayah, dan sel grid historis (`2°`/`4°`) lengkap dengan legenda warna, 4 kartu metrik okupansi/sparsity, serta tabel perbandingan interaktif `2°` vs `4°` (PRD §3.2).
- **Ekspor Data Terfilter (CSV & GeoJSON):** tombol `Unduh CSV` dan `Unduh GeoJSON` di panel *Daftar Kejadian* mengekspor langsung subset data sesuai seluruh filter aktif (termasuk 21 kolom lengkap beserta jarak pulau terdekat untuk kejadian lepas pantai dan penafian non-prediksi).
- **Filter bersama tersinkron di URL:** mode (`Live`, `Historis`, `Replay`), periode cepat (`30 hari`, `1 tahun`, `2006-2026`) atau rentang tanggal kustom (UTC), wilayah, band magnitudo, dan band kedalaman.
- **Statistik & Klasifikasi Wilayah:** 4 kartu ringkas, tabel peringkat 7 kelompok pulau daratan Indonesia + 3 kategori non-daratan yang direkonsiliasi 100%, lengkap dengan sparkline tahunan dan klik baris untuk menyaring peta.
- **Analisis Pulau Terdekat (Fitur P1, Khusus Episenter Lepas Pantai):** toggle terpisah `Pulau Terdekat (Laut)` di panel wilayah, toggle `Kolom pulau terdekat` di daftar kejadian, dan baris jarak geodetik di laci detail. Jarak dihitung menggunakan `ST_Distance` WGS84 pada PostGIS terhadap subdivisi lossless poligon beku GADM v4.1 Indonesia (`17.870` sub-poligon) dengan ambang terukur (`<= 50 km`, `<= 100 km`, `<= 200 km`, `Semua jarak`), tanpa pernah melabeli episenter laut sebagai gempa daratan.
- **Distribusi & Line Chart Tren:** distribusi band magnitudo dan kedalaman, grafik garis tren `Tahunan`/`Bulanan` dengan area hover vertikal penuh, penanda garis putus-putus `Saat ini` untuk periode parsial 2026, serta alternatif `Tampilan tabel`.
- **Lokalisasi Bahasa Indonesia (PUEBI):** format angka desimal koma, tanggal lengkap UTC (`15 Desember 2026, 14:05:26 UTC`), koordinat (`LU/LS, BT/BB`), dan penerjemahan keterangan lokasi USGS ke bahasa Indonesia baku.
- **Responsif & Aksesibel:** tata letak desktop, tablet, dan mobile (`360px`) dengan 4 tab navigasi bawah, target sentuh `>= 44px`, navigasi keyboard (`Tab`, `Escape`), serta kontras warna sesuai WCAG AA.

---

## Galeri Tampilan

### Analitik Klasifikasi Wilayah, Distribusi & Tren Tahunan
Rekonsiliasi 10 kategori wilayah (`22.164` kejadian, 100% cocok), distribusi band magnitudo dan kedalaman, serta grafik garis tren 21 tahun (`2006-2026`) dengan penanda garis putus-putus `Saat ini` untuk periode parsial 2026:

![Klasifikasi Wilayah, Distribusi Magnitudo/Kedalaman, dan Grafik Garis Tren](docs/screenshots/dashboard-analytics-trends.png)

### Analisis Pulau Terdekat untuk Episenter Lepas Pantai (P1)
Disajikan terpisah dari klasifikasi daratan melalui toggle `Pulau Terdekat (Laut)` dengan pilihan ambang jarak geodetik WGS84 (`<= 50 km`, `<= 100 km`, `<= 200 km`, `Semua jarak`) dan rekonsiliasi 100% terhadap seluruh `18.476` kejadian `Lepas pantai`:

![Analisis Pulau Terdekat Episenter Lepas Pantai](docs/screenshots/dashboard-nearest-islands.png)

### Perbandingan Kepadatan & Sparsity Grid Historis `2°` vs `4°` (PRD §3.2)
Lapisan `Grid historis` menampilkan perbandingan langsung kandidat ukuran sel `2°` (`240` sel, okupansi `71,67%`, sparsity `28,33%`, rata-rata `128,9` / median `44,5` / maks `1.572` kejadian per sel) terhadap `4°` (`60` sel, okupansi `86,67%`, sparsity `13,33%`, rata-rata `426,2` / median `200,5` / maks `3.510` kejadian per sel) secara real-time mengikuti filter aktif:

![Peta Grid Historis dan Perbandingan Sparsity 2 Derajat vs 4 Derajat](docs/screenshots/dashboard-grid-sparsity.png)

### Detail Kejadian, Lokalisasi PUEBI & Riwayat Revisi
Klik kejadian pada peta atau daftar langsung memusatkan episenter asli dan membuka laci detail berformat tanggal Indonesia, koordinat `LU/LS, BT/BB`, terjemahan lokasi PUEBI, serta riwayat revisi sumber:

![Detail Kejadian dan Sorotan Titik Episenter](docs/screenshots/dashboard-detail-drawer.png)

### Isolasi Mode Replay & Observabilitas Operasional
Namespace `replay` menampilkan banner eksplisit `SIMULASI: bukan data produksi` dan data uji terpisah (`994` kejadian unik) tanpa mencemari produksi (`22.164`). Pemantauan operasional dipisahkan di Grafana (`magnitara-ops-v1`):

![Mode Simulasi Replay Terisolasi](docs/screenshots/dashboard-replay-isolation.png)

![Dashboard Operasional Grafana](docs/screenshots/grafana-ops.png)

### Responsif Mobile (`390px`)
Navigasi bawah 4 tab (`Monitoring`, `Wilayah`, `Tren`, `Tentang`) tanpa menu hamburger dan `0` overflow horizontal:

<p align="center">
  <img src="docs/screenshots/dashboard-mobile.png" alt="Tampilan Mobile Magnitara dengan 4 Tab Navigasi Bawah" width="320" />
</p>

---

## Struktur Direktori

```text
.
├── .github/workflows/       # CI GitHub Actions (Python unit test, Rust test+clippy, build dashboard)
├── config/                  # Aturan pemetaan 34 provinsi GADM v4.1 -> 7 kelompok pulau
├── data/
│   ├── manifests/           # Manifest & checksum SHA-256 dataset beku + hasil benchmark Tahap 5
│   ├── curated/             # Hasil audit klasifikasi (JSONL mentah diabaikan Git)
│   ├── raw/                 # Tempat menyimpan arsip unduhan USGS, GADM & Natural Earth (diabaikan Git)
│   └── reference/           # GeoPackage referensi wilayah hasil potong bbox (diabaikan Git)
├── db/migrations/           # Skema PostGIS produksi (public) dan isolasi replay
├── docs/
│   ├── diagrams/            # Diagram arsitektur alur data (SVG & PNG @2x)
│   └── screenshots/         # Tangkapan layar verifikasi dashboard & Grafana
├── observability/           # Konfigurasi Prometheus dan provisioning dashboard Grafana
├── pipeline/                # Skrip Python modular (tanpa Jupyter Notebook)
│   ├── common/              # Kontrak 12 kolom, normalisasi, hash payload, klasifikasi band
│   ├── batch/               # Pembekuan snapshot USGS, fetch partisi, loader PostGIS
│   ├── geo/                 # Pemotong poligon GADM v4.1 (lokal), klasifikasi spasial, export GeoJSON publik (Natural Earth 1:10m)
│   └── benchmarks/          # Runner benchmark & verifikasi end-to-end Tahap 5
├── services/
│   ├── api/                 # Layanan #8: REST API berbasis Laravel Rust (Cargo.toml, src/)
│   ├── dashboard/           # Layanan #9: Frontend React + TypeScript + MapLibre GL JS
│   ├── collector/           # Layanan #1: Poller feed USGS & replay producer
│   ├── spark/               # Layanan #5: Job batch Parquet & Spark Structured Streaming
│   └── airflow/dags/        # Layanan #6: DAG backfill & rekonsiliasi berkala
├── tests/                   # Unit & integrasi test Python (pipeline, P1, grid/ekspor, GeoJSON publik)
├── Magnitara-Laporan-Stage-5.md  # Laporan hasil benchmark & verifikasi Tahap 5
├── PRD-Magnitara-v2.md      # Product Requirements Document v2
├── REQUIREMENTS.txt         # Penguncian versi toolchain host, Python, Rust, Node, dan Docker
└── docker-compose.yml       # Definisi 11 layanan dengan batas memori
```

---

## Prasyarat & Instalasi

Daftar lengkap versi terkunci tersedia di `REQUIREMENTS.txt`, `requirements.txt`, `rust-toolchain.toml` (`1.100.1`), dan `.nvmrc` (`24.21.0`).

1. **Siapkan environment variable:**
   ```bash
   cp .env.example .env
   ```
2. **Siapkan Python virtual environment (membutuhkan GDAL/OGR sistem):**
   ```bash
   python3 -m venv --system-site-packages .venv
   .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
   ```
3. **Unduh data mentah (tidak disimpan di Git karena ukuran file besar & ketentuan lisensi):**
   - Arsip USGS FDSN (`2006-01-01` s.d. `2026-12-15T16:17:11.230Z`, kotak `-12..8`, `94..142`, `M >= 4.5`) ke `data/raw/usgs/usgs_2006_2026.geojson` (domain publik USGS).
   - Poligon global GADM v4.1 (`gadm_410-levels.gpkg`) dari https://geodata.ucdavis.edu/gadm/gadm4.1/gadm_410-levels.zip dan ekstrak ke `data/raw/gadm/gadm_410-levels.gpkg` (khusus penggunaan lokal/akademik non-komersial sesuai https://gadm.org/license.html; berkas geometri GADM tidak diredistribusikan di repositori ini).
   - *(Opsional untuk membangun ulang lapisan peta publik)* Vektor **Natural Earth 1:10m** (`ne_10m_admin_1_states_provinces.zip` dan `ne_10m_admin_0_countries.zip`, **Public Domain** — https://www.naturalearthdata.com/about/terms-of-use/) ke `data/raw/natural_earth/`, lalu jalankan `python3 -m pipeline.geo.export_display_geojson`. Berkas hasil `services/dashboard/public/geo/nusantara_regions_simplified.geojson` sudah tersedia di repositori ini (*Made with Natural Earth*).

---

## Menjalankan Pipeline & Layanan Lokal

### 1. Bangun Data Referensi & Muat ke PostGIS

```bash
# Nyalakan PostGIS
docker compose --profile core up -d postgis

# Bekukan snapshot USGS, potong poligon GADM v4.1, klasifikasikan, dan muat ke PostGIS
.venv/bin/python -m pipeline.batch.freeze_usgs_snapshot
.venv/bin/python -m pipeline.geo.build_reference_polygons
.venv/bin/python -m pipeline.geo.classify_events
.venv/bin/python -m pipeline.batch.load_postgis
```

### 2. Jalankan API (Laravel Rust) & Dashboard Secara Lokal

Terminal 1 (Backend API di http://127.0.0.1:8080):
```bash
cd services/api
SERVER_HOST=127.0.0.1 \
SERVER_PORT=8080 \
DB_MAX_CONNECTIONS=16 \
DATABASE_URL="postgresql://magnitara:magnitara_dev_change_me@127.0.0.1:5432/magnitara" \
PARTIAL_YEAR=2026 \
PARTIAL_YEAR_CUTOFF_UTC="2026-12-15T16:17:11.230Z" \
cargo run -- serve
```

Terminal 2 (Dashboard di http://127.0.0.1:3000):
```bash
cd services/dashboard
npm ci
VITE_API_PROXY="http://127.0.0.1:8080" npm run dev -- --host 127.0.0.1 --port 3000
```

### 3. Menjalankan Profil Docker Compose

```bash
# Layanan inti (PostGIS + API Laravel Rust + Dashboard)
docker compose --profile core up -d --build

# Seluruh 11 layanan (termasuk Kafka, Spark, Airflow, Collector, Prometheus, Grafana)
docker compose --profile full up -d --build
```

---

## Endpoint API (`magnitara-api`)

Seluruh endpoint bersifat **read-only** (`GET`) dan menerima parameter filter bersama (`dataset=production|replay`, `start`, `end`, `region`, `mag_band`, `depth_band`):

- `GET /health` : status layanan dan koneksi database PostGIS
- `GET /metrics` : metrik Prometheus (jumlah permintaan & latensi)
- `GET /api/v1/feed-status` : status polling feed USGS, usia data, dan indikator `is_stale`
- `GET /api/v1/events` : daftar kejadian terpaginasi (`format=list`) atau FeatureCollection peta (`format=geojson`)
- `GET /api/v1/events/export` : ekspor unduhan terfilter dalam format RFC 4180 CSV (`format=csv`, `21` kolom, mempertahankan `null` sebagai sel kosong) atau GeoJSON (`format=geojson` beserta metadata & penafian)
- `GET /api/v1/events/{source}/{source_event_id}` : detail lengkap kejadian beserta riwayat revisi
- `GET /api/v1/analytics/summary` : ringkasan total kejadian, magnitudo maksimum, kedalaman median/rentang, dan proporsi lepas pantai
- `GET /api/v1/analytics/regions` : rekonsiliasi 10 kategori wilayah & peringkat 7 pulau daratan Indonesia
- `GET /api/v1/analytics/nearest-islands` : analisis pulau Indonesia terdekat (geodetik WGS84) khusus episenter `Lepas pantai` dengan parameter `max_distance_km` (`50`, `100`, `200`) atau `unbounded=true`
- `GET /api/v1/analytics/distributions` : distribusi band magnitudo dan band kedalaman
- `GET /api/v1/analytics/trends` : seri waktu tahunan (`granularity=year`) atau bulanan (`granularity=month`)
- `GET /api/v1/analytics/grid` : agregasi grid historis (`step=2` atau `step=4`) lengkap dengan metrik okupansi, sparsity, median/P90, dan perbandingan `2°` vs `4°`

---

## Pengujian & Hasil Benchmark (Tahap 1 s.d. Tahap 5 Selesai)

Seluruh pengujian dan benchmark dijalankan secara lokal pada tumpukan 11 container penuh (`docker compose --profile full`) di host Linux 11 GiB RAM. Artefak mentah tersimpan di `data/manifests/stage5_benchmark_v1.json` dan rincian lengkap di `Magnitara-Laporan-Stage-5.md`.

### 1. Uji Otomatis Unit, Linting & E2E
- **Unit & integrasi test Python (`pipeline`, `services/collector`, integrasi PostGIS P1, grid sparsity & ekspor API, serta verifikasi GeoJSON publik Natural Earth):** `32` pengujian (`20/20` offline lulus di CI + `12` pengujian integrasi lokal PostGIS/API/GADM; jalankan `.venv/bin/python -m unittest discover -s tests -v`).
- **Rust API (`services/api`):** `9/9` `cargo test` lulus; `cargo clippy --all-targets -- -D warnings` `0` peringatan; endpoint P1 `/api/v1/analytics/nearest-islands` terukur `p50 = 25,51 ms` dan `p95 = 52,86 ms` (`18.476` lepas pantai), endpoint `/api/v1/analytics/grid` (`2°` + perbandingan `4°`) terukur `p95 = 14,81 ms`, serta ekspor penuh `22.164` kejadian `/api/v1/events/export` terukur `p95 = 196,38 ms` (CSV `5,69 MB`) dan `p95 = 170,89 ms` (GeoJSON `14,97 MB`, `magnitara-api` `91,53 MiB / 256 MiB`).
- **Frontend Dashboard (`services/dashboard`):** `npm run build` (`tsc --noEmit && vite build`) lulus tanpa galat; uji Playwright E2E pada container produksi (`http://127.0.0.1:3000`) lulus untuk mode `Historis` (`2006-2026`, `22.164` kejadian, `M 8,4`), lapisan `Grid historis` (`2°` vs `4°` interaktif), unduhan browser asli `Unduh CSV` (`5,69 MB`) dan `Unduh GeoJSON` (`14,97 MB`), `Live` (`usgs_4.5_day`, `is_stale: false`), `Replay` (`994` kejadian terisolasi + banner `SIMULASI: bukan data produksi`), dan mobile `360px` (`4` tab bawah, target sentuh `>= 44px`, `0` overflow horizontal, `0` galat JS, `0` respons HTTP `>= 400`).

### 2. Benchmark Latensi API & Replay Stres (Terukur)

| Metrik Pengukuran | Target PRD v2 | Hasil Terukur | Status |
|---|---|---|---|
| API `GET /api/v1/events?format=geojson` (`22.164` titik penuh 2006-2026, `N=30`) | `p95 <= 1.000 ms` | `p50 = 248,48 ms`, **`p95 = 281,19 ms`** (`magnitara-api` `76,95 MiB / 256 MiB`) | Lulus |
| API agregasi penuh 2006-2026 (`summary`, `regions`, `nearest-islands`, `distributions`, `trends`, `grid 2°/4°`, `N=30`) | `p95 <= 1.000 ms` | **`p95 = 8,01 ms` s.d. `52,86 ms`** (seluruh endpoint lulus) | Lulus |
| Ekspor penuh `22.164` kejadian (`GET /api/v1/events/export`, `N=10`) | `p95 <= 1.000 ms`, `0` OOM | CSV `5,69 MB`: **`p95 = 196,38 ms`**; GeoJSON `14,97 MB`: **`p95 = 170,89 ms`** (`91,53 MiB / 256 MiB`) | Lulus |
| Replay stres terisolasi (`1.000` event @ `10,0 event/detik` via Kafka -> Spark -> PostGIS -> API) | `p95 <= 30,0 dtk` | `p50 = 1,893 dtk`, **`p95 = 3,063 dtk`**, `p99 = 4,000 dtk`, `max = 5,200 dtk` | Lulus |
| Isolasi produksi & anti-duplikasi | `0` bocor ke `public`, `0` duplikat | `public.events_current` tetap `22.164` (`0` baris replay); `replay.events_current = 994` (`994` unik), `replay.event_revisions = 998` | Lulus |
| Uji revisi out-of-order (`us10004ddf`) & restart checkpoint Spark | Revisi lebih baru menang; restart tidak menggandakan data | `us10004ddf` menang `M 4,8` (`+0,2`) dengan `3` revisi unik; pasca-restart jumlah baris identik (`0` duplikat) | Lulus |
| Jejak memori 11 container aktif bersamaan (`cgroup v2`) | `<= 6,0 GiB`, `0` OOM | Plafon `mem_limit`: `5,78 GiB`; RSS+swap gabungan: **`2,991 GiB`**; jumlah puncak individu (`sum of peaks`): **`3,410 GiB`**; `0` OOM, `0` restart | Lulus |
| Observabilitas & orkestrasi (`:9090`, `:3001`, `:8088`) | Target `up`, dashboard ter-provision, DAG valid | 3/3 target Prometheus `up`, Grafana `magnitara-ops-v1` aktif, Airflow memuat `magnitara_batch_archive_pipeline` (`0` import errors) | Lulus |

### 3. Menjalankan Ulang Benchmark Tahap 5

```bash
.venv/bin/python -m pipeline.benchmarks.run_stage5_benchmark \
  --api-iterations 30 \
  --replay-count 1000 \
  --replay-rate 10.0 \
  --output data/manifests/stage5_benchmark_v1.json
```

---

## Alur Demo Portofolio (5 Menit)

Setelah menjalankan `docker compose --profile full up -d`:

1. **Monitoring & Peta Nusantara (`http://127.0.0.1:3000/`):** pilih periode `2006-2026`, arahkan kursor atau klik lingkaran cluster untuk membuka pratinjau ringkasan cluster, lalu klik `Detail terkuat` untuk melihat pembongkaran cluster ke titik episenter asli beserta laci detail dan riwayat revisi.
2. **Rekonsiliasi Wilayah & Tren Parsial:** klik salah satu baris pulau di tabel *Klasifikasi & Peringkat Wilayah* (misalnya `Papua`), perhatikan peta, 4 kartu ringkas, distribusi magnitudo/kedalaman, dan grafik garis tren 21 tahun ikut tersaring konsisten dengan URL tersinkron.
3. **Isolasi Namespace Replay (`http://127.0.0.1:3000/?mode=replay&preset=all&start=2006-01-01T00:00:00.000Z&end=2026-12-31T23:59:59.000Z`):** tunjukkan banner `SIMULASI: bukan data produksi` yang membaca skema `replay.*` terpisah dari angka produksi `22.164`.
4. **Observabilitas & Orkestrasi Operasional:** buka Grafana (`http://127.0.0.1:3001/`, akun `admin` / `magnitara_ops`) untuk metrik `Feed Age`, `Collector Poll Duration`, dan `API Request Rate`, lalu tunjukkan target scrape di Prometheus (`http://127.0.0.1:9090/targets`), klaster Spark (`http://127.0.0.1:8081/`), dan DAG Airflow (`http://127.0.0.1:8088/`).
