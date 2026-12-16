# Magnitara

Platform pemantauan katalog gempa bumi tercatat dan klasifikasi wilayah geospasial untuk kawasan Nusantara (lintang `-12°` sampai `8°`, bujur `94°` sampai `142°`, `M >= 4,5`), berbasis data terbuka **USGS FDSN / GeoJSON Feed**, poligon referensi beku **GADM v4.1 (EPSG:4326)**, **PostGIS**, API **Laravel Rust**, dan dashboard interaktif **MapLibre GL JS**.

> **Batas ruang lingkup:** Magnitara menampilkan gempa `M >= 4,5` yang tercatat di katalog USGS dalam kotak geografis Nusantara, termasuk kejadian lepas pantai dan negara tetangga. Aplikasi ini bukan sistem prediksi gempa, bukan peringatan dini tsunami, dan bukan informasi keselamatan. Jumlah kejadian tercatat tidak sama dengan tingkat bahaya.

---

## Ringkasan Dataset & Klasifikasi Spasial

Seluruh angka di bawah ini berasal dari arsip beku yang diverifikasi pada `data/manifests/usgs_snapshot_v1.json`, `data/manifests/gadm41_reference_v1.json`, dan `data/curated/classification_audit_v1.json`.

- **Rentang arsip beku:** 1 Januari 2016 s.d. 15 Desember 2026, 16:17:11 UTC (tahun 2026 bersifat parsial).
- **Jumlah kejadian valid:** `11.404` kejadian (`0` dikarantina, `0` duplikat).
- **Poligon referensi beku:** GADM v4.1 (`EPSG:4326`), `34` provinsi Indonesia (`ADM_1`) dan `11` negara tetangga yang beririsan dengan kotak pencarian (`AUS`, `BRN`, `CCK`, `CXR`, `MYS`, `PHL`, `PLW`, `PNG`, `SGP`, `THA`, `TLS`); `0` geometri tidak valid.
- **Aturan klasifikasi deterministik:** `ST_Covers` di backend dengan prioritas `Indonesia -> Negara tetangga -> urutan kode alfabetis`. Nama `place` USGS tidak dipakai sebagai penentu pulau. Paritas uji Python GDAL vs PostGIS menghasilkan `0` selisih dari `500` sampel acak.
- **Konservasi kategori (total 100% = `11.404`):**
  - **Lepas pantai:** `9.431` (`82,70%`)
  - **Daratan Indonesia (subtotal):** `1.622` (`14,22%`): Papua `551`, Sulawesi `296`, Sumatra `274`, Maluku `242`, Bali-Nusa Tenggara `171`, Jawa `80`, Kalimantan `8`
  - **Negara tetangga:** `351` (`3,08%`): Filipina `275`, Papua Nugini `64`, Timor Leste `10`, Malaysia `2`
  - **Tidak terpetakan:** `0` (`0,00%`)

---

## Arsitektur 11 Layanan

Didefinisikan di `docker-compose.yml` dengan profil `core`, `streaming`, `batch`, `observability`, dan `full` (total alokasi batas memori seluruh container `5.760 MiB` atau `5,625 GiB`, di bawah batas `6,0 GiB`).

| # | Layanan | Teknologi | Peran | Port Lokal |
|---|---|---|---|---|
| 1 | `usgs-collector` | Python 3.12 | Polling USGS GeoJSON feed + metrik Prometheus | `9101` |
| 2 | `kafka` | Apache Kafka 3.7 (KRaft) | Broker event streaming (topik produksi & replay terpisah) | `9092` |
| 3 | `postgis` | PostgreSQL 16 + PostGIS 3.4 | Gudang spasial (`public` produksi & `replay` simulasi) | `5432` |
| 4 | `spark-master` | Apache Spark 3.5 | Koordinator klaster Spark lokal | `8081` |
| 5 | `spark-worker` | Apache Spark 3.5 | Eksekutor job batch & streaming | `8082` |
| 6 | `spark-streaming` | PySpark Structured Streaming | Konsumsi Kafka, klasifikasi, upsert idempoten | - |
| 7 | `airflow` | Apache Airflow 2.10 (standalone) | Orkestrasi backfill historis & rekonsiliasi | `8085` |
| 8 | `magnitara-api` | **Laravel Rust (`laravel-rust = "=0.3.0"`)** | REST API read-only (Axum + Tokio + PostgreSQL) + `/metrics` | `8080` |
| 9 | `dashboard` | React 19 + TypeScript + Vite + MapLibre GL JS | Antarmuka web publik read-only (Nginx di produksi) | `3000` |
| 10 | `prometheus` | Prometheus 2.55 | Pengumpulan metrik API & collector | `9090` |
| 11 | `grafana` | Grafana 11.3 | Dashboard pemantauan operasional | `3001` |

---

## Fitur Dashboard

- **Peta Sebaran Episenter (MapLibre GL JS):** basemap vektor mandiri dari poligon beku GADM v4.1 dan garis lintang/bujur 4° (tanpa kunci API pihak ketiga), lingkaran cluster netral, pratinjau hover/klik untuk cluster, titik tunggal, poligon wilayah, dan sel grid historis (`2°`/`4°`), serta tombol `Perbesar area` dan `Detail terkuat` yang langsung mengurai cluster ke titik episenter asli.
- **Filter bersama tersinkron di URL:** mode (`Live`, `Historis`, `Replay`), periode cepat (`30 hari`, `1 tahun`, `2016-2026`) atau rentang tanggal kustom (UTC), wilayah, band magnitudo, dan band kedalaman.
- **Statistik & Klasifikasi Wilayah:** 4 kartu ringkas, tabel peringkat 7 kelompok pulau daratan Indonesia + 3 kategori non-daratan yang direkonsiliasi 100%, lengkap dengan sparkline tahunan dan klik baris untuk menyaring peta.
- **Distribusi & Line Chart Tren:** distribusi band magnitudo dan kedalaman, grafik garis tren `Tahunan`/`Bulanan` dengan area hover vertikal penuh, penanda garis putus-putus `Saat ini` untuk periode parsial 2026, serta alternatif `Tampilan tabel`.
- **Lokalisasi Bahasa Indonesia (PUEBI):** format angka desimal koma, tanggal lengkap UTC (`15 Desember 2026, 14:05:26 UTC`), koordinat (`LU/LS, BT/BB`), dan penerjemahan keterangan lokasi USGS ke bahasa Indonesia baku.
- **Responsif & Aksesibel:** tata letak desktop, tablet, dan mobile (`360px`) dengan 4 tab navigasi bawah, target sentuh `>= 44px`, navigasi keyboard (`Tab`, `Escape`), serta kontras warna sesuai WCAG AA.

---

## Struktur Direktori

```text
.
├── config/                  # Aturan pemetaan 34 provinsi GADM v4.1 -> 7 kelompok pulau
├── data/
│   ├── manifests/           # Manifest & checksum SHA-256 dataset beku (dilacak Git)
│   ├── curated/             # Hasil audit klasifikasi (JSONL mentah diabaikan Git)
│   ├── raw/                 # Tempat menyimpan arsip unduhan USGS & GADM (diabaikan Git)
│   └── reference/           # GeoPackage referensi wilayah hasil potong bbox (diabaikan Git)
├── db/migrations/           # Skema PostGIS produksi (public) dan isolasi replay
├── observability/           # Konfigurasi Prometheus dan provisioning dashboard Grafana
├── pipeline/                # Skrip Python modular (tanpa Jupyter Notebook)
│   ├── common/              # Kontrak 12 kolom, normalisasi, hash payload, klasifikasi band
│   ├── batch/               # Pembekuan snapshot USGS, fetch partisi, loader PostGIS
│   └── geo/                 # Pemotong poligon GADM v4.1, klasifikasi spasial, export GeoJSON
├── services/
│   ├── api/                 # Layanan #8: REST API berbasis Laravel Rust (Cargo.toml, src/)
│   ├── dashboard/           # Layanan #9: Frontend React + TypeScript + MapLibre GL JS
│   ├── collector/           # Layanan #1: Poller feed USGS & replay producer
│   ├── spark/               # Layanan #6: Job batch Parquet & Spark Structured Streaming
│   └── airflow/dags/        # Layanan #7: DAG backfill & rekonsiliasi berkala
├── tests/                   # Unit test Python (Tahap 2, 3, dan 4)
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
3. **Unduh data mentah (tidak disimpan di Git karena ukuran file besar):**
   - Arsip USGS FDSN (`2016-01-01` s.d. `2026-12-15T16:17:11.230Z`, kotak `-12..8`, `94..142`, `M >= 4.5`) ke `data/raw/usgs/usgs_2016_2026.geojson`.
   - Poligon global GADM v4.1 (`gadm_410-levels.gpkg`) dari https://geodata.ucdavis.edu/gadm/gadm4.1/gadm_410-levels.zip dan ekstrak ke `data/raw/gadm/gadm_410-levels.gpkg`.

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

Seluruh endpoint bersifat **read-only** (`GET`) dan menerima parameter filter bersama (`mode`, `start`, `end`, `region`, `mag_band`, `depth_band`):

- `GET /health` : status layanan dan koneksi database PostGIS
- `GET /metrics` : metrik Prometheus (jumlah permintaan & latensi)
- `GET /api/v1/feed-status` : status polling feed USGS, usia data, dan indikator `is_stale`
- `GET /api/v1/events` : daftar kejadian terpaginasi (`format=list`) atau FeatureCollection peta (`format=geojson`)
- `GET /api/v1/events/{source}/{source_event_id}` : detail lengkap kejadian beserta riwayat revisi
- `GET /api/v1/analytics/summary` : ringkasan total kejadian, magnitudo maksimum, kedalaman median/rentang, dan proporsi lepas pantai
- `GET /api/v1/analytics/regions` : rekonsiliasi 10 kategori wilayah & peringkat 7 pulau daratan Indonesia
- `GET /api/v1/analytics/distributions` : distribusi band magnitudo dan band kedalaman
- `GET /api/v1/analytics/trends` : seri waktu tahunan (`granularity=year`) atau bulanan (`granularity=month`)
- `GET /api/v1/analytics/grid` : agregasi grid historis (`step=2` atau `step=4`)

---

## Pengujian & Status Progres

Hasil pengujian yang sudah dijalankan dan terverifikasi secara lokal:

- **Unit test Python (`pipeline` & `services/collector`):** `21/21` lulus (`.venv/bin/python -m unittest discover -s tests -v`).
- **Rust API (`services/api`):** `6/6` `cargo test` lulus; `cargo clippy --all-targets -- -D warnings` `0` peringatan; seluruh endpoint teruji HTTP `200` terhadap PostGIS lokal (`11.404` data).
- **Frontend Dashboard (`services/dashboard`):** `npm run build` (`tsc --noEmit && vite build`) lulus tanpa galat; terverifikasi pada desktop (`1440px`), tablet (`900px`), dan mobile (`360px`) termasuk pembesaran teks 200%.
- **Tahap berikutnya (Tahap 5):** uji replay stress (`1.000` kejadian pada `10 events/s`), pengukuran resmi latensi p95 API terhadap target PRD (`<= 1 detik`), dan pemantauan jejak RAM seluruh 11 container (`<= 6,0 GiB`).
