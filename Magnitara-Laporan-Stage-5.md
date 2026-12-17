# Magnitara: Laporan Verifikasi & Benchmark Tahap 5

**Tanggal uji (UTC):** `2026-12-17T05:51:43Z`  
**Host pengujian:** Linux x86_64 (Fedora 45, 11 GiB RAM fisik, 8 GiB swap, 12 vCPU)  
**Artefak pengukuran terstruktur:** [`data/manifests/stage5_benchmark_v1.json`](data/manifests/stage5_benchmark_v1.json)  
**Skrip benchmark modular:** [`pipeline/benchmarks/run_stage5_benchmark.py`](pipeline/benchmarks/run_stage5_benchmark.py)

> **Catatan ruang lingkup:** Seluruh metrik di bawah ini adalah hasil pengukuran langsung pada 11 container Docker yang berjalan bersamaan (`docker compose --profile full`). Magnitara menampilkan katalog gempa tercatat USGS (`M >= 4,5`, kotak `-12°..8°`, `94°..142°`) dan bukan sistem prediksi gempa maupun peringatan dini tsunami.

---

## 1. Ringkasan Kelulusan Kriteria Tahap 5 (PRD v2)

| Kriteria PRD v2 | Target | Hasil Terukur | Status |
|---|---|---|---|
| Seluruh 11 layanan aktif bersamaan | 11/11 berjalan, 0 OOM, 0 crash loop | 11/11 `Up`, `0` OOM, `0` restart | **LULUS** |
| Budget memori 11 layanan aktif | Total `<= 6,0 GiB` tanpa OOM | Plafon `mem_limit`: `5,78 GiB`; RSS+swap gabungan: `2,991 GiB`; jumlah puncak cgroup (`sum of peaks`): `3,410 GiB` | **LULUS** |
| Latensi kueri peta & agregasi API (dataset penuh `11.404` baris) | `p95 <= 1.000 ms` (`<= 1 detik`) | `12/12` endpoint lulus; p95 tertinggi `87,02 ms` (`events_geojson_full`) | **LULUS** |
| Replay stres terisolasi (`>= 1.000` event @ `10 event/detik`) | `p95 ingest-ke-API <= 30 detik` | `p50 = 1,893 dtk`, **`p95 = 3,063 dtk`**, `p99 = 4,000 dtk`, `max = 5,200 dtk` (`994` event unik) | **LULUS** |
| Isolasi namespace produksi vs replay | `0` baris replay/synthetic di `public` | `public.events_current` tetap `11.404` sebelum & sesudah uji; `0` baris `replay`/`synthetic` di `public` | **LULUS** |
| Duplikasi & revisi out-of-order | `0` duplikat di `events_current`; revisi lama tidak menimpa revisi lebih baru | `replay.events_current`: `994` baris = `994` unik; `us10004ddf` menang `M 4,8` (`+0,2`) dengan `3` revisi unik (duplikat identik diabaikan, revisi lama `4,5` tercatat tanpa menimpa) | **LULUS** |
| Idempotensi restart checkpoint Spark | Restart streaming tidak menggandakan data | Pasca-restart `magnitara-streaming-job` & consumer replay: `public = 11.404`, `replay = 994`, `replay.event_revisions = 998` | **LULUS** |
| Observabilitas & orkestrasi | Prometheus scrape `up`, Grafana ter-provision, Airflow DAG valid | 3/3 target Prometheus `up`, Grafana 11.3.1 sehat + dashboard `magnitara-ops-v1`, Airflow memuat `magnitara_batch_archive_pipeline` (`0` import errors) | **LULUS** |
| E2E Dashboard di container produksi (`http://127.0.0.1:3000`) | `0` galat JS, `0` respons 4xx/5xx pada Historis, Live, Replay, Mobile `360px` | 4 skenario Playwright lulus bersih (`0` pageerror, `0` HTTP `>= 400`, banner `SIMULASI: bukan data produksi` aktif di mode Replay) | **LULUS** |

---

## 2. Benchmark Latensi API Laravel Rust (Dataset Penuh `11.404` Baris)

Pengujian dijalankan terhadap container `magnitara-api` (`laravel-rust = "=0.3.0"`, release binary di `debian:bookworm-slim`, `APP_ENV=production`) sebanyak `N = 30` iterasi per endpoint (ditambah 1 permintaan pemanasan) pada rentang arsip beku penuh `2016-01-01T00:00:00Z` s.d. `2026-12-15T16:17:11.230Z`.

| Endpoint | Baris / Scope | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) | SLA `<= 1.000 ms` |
|---|---:|---:|---:|---:|---:|---|
| `GET /health` | DB ping | 1,24 | 1,67 | 1,84 | 1,84 | Lulus |
| `GET /api/v1/feed-status` | Status polling live | 1,39 | 1,84 | 1,87 | 1,87 | Lulus |
| `GET /api/v1/events/usgs_fdsn/us6000slss` | Detail + revisi | 1,26 | 2,36 | 2,69 | 2,69 | Lulus |
| `GET /api/v1/analytics/regions` | `11.404` (10 kategori) | 3,60 | 4,36 | 4,60 | 4,60 | Lulus |
| `GET /api/v1/analytics/summary` (filter `Papua` + `5.0-<6.0`) | `142` | 3,81 | 5,55 | 6,52 | 6,52 | Lulus |
| `GET /api/v1/analytics/trends?granularity=year` | `11.404` (11 tahun) | 12,71 | 15,15 | 16,55 | 16,55 | Lulus |
| `GET /api/v1/analytics/grid?step=2` | `11.404` (grid 2°) | 5,53 | 16,21 | 16,61 | 16,61 | Lulus |
| `GET /api/v1/analytics/trends?granularity=month` | `11.404` (132 bulan) | 15,91 | 17,86 | 20,02 | 20,02 | Lulus |
| `GET /api/v1/analytics/distributions` | `11.404` (mag & kedalaman) | 6,76 | 25,20 | 26,72 | 26,72 | Lulus |
| `GET /api/v1/analytics/summary` (penuh) | `11.404` | 18,34 | 29,79 | 31,23 | 31,23 | Lulus |
| `GET /api/v1/events?format=list&page=1&per_page=25` | `11.404` | 37,97 | 56,05 | 57,49 | 57,49 | Lulus |
| `GET /api/v1/events?format=geojson` | `11.404` titik GeoJSON | 55,89 | **87,02** | 89,74 | 89,74 | Lulus |

**Catatan rekayasa:**
- Seluruh query agregasi langsung berindeks pada PostGIS berjalan di kisaran `4,36 ms` hingga `29,79 ms` (p95), sehingga sesuai keputusan PRD tidak diperlukan *materialized view* terpisah.
- Optimasi serialisasi GeoJSON dari `Vec<serde_json::Value>` ke struct Rust terketik (`GeoJsonFeatureCollection` di `services/api/src/handlers.rs`) menurunkan p95 `events_geojson_full` dari `501,43 ms` menjadi `87,02 ms` (`5,8x` lebih cepat) dan menurunkan puncak memori `magnitara-api` dari `128 MiB` (+ `128 MiB` swap) menjadi `58,9 MiB` (`0 MiB` swap).

---

## 3. Uji Stres Replay Terisolasi, Revisi Out-of-Order & Idempotensi Checkpoint

- **Konfigurasi producer:** `services/collector/replay_producer.py` mengirim `1.000` pesan ke topik terisolasi `magnitara.events.replay` pada laju tepat `10,0 event/detik` selama `100,0 detik` dengan opsi `--with-revisions`.
- **Konfigurasi consumer:** Spark Structured Streaming (`services/spark/streaming_ingest.py --namespace replay --trigger-seconds 2`) berjalan pada klaster Spark bersamaan dengan consumer live produksi (`magnitara-streaming-job`), memanggil fungsi `replay.upsert_replay_event_revision`.
- **Akuntansi catatan & anti-duplikasi:**
  - 2 kejadian pertama dikirim masing-masing dalam 4 varian (`initial`, duplikat identik, revisi lebih baru `+0,2 M` & `+10 menit`, revisi terlambat `-0,1 M` & `-10 menit`) = `8` pesan untuk `2` kejadian unik (`6` revisi unik).
  - 992 pesan berikutnya adalah 992 kejadian unik.
  - Total di `replay.events_current`: **`994` baris (`994` unik)**, `0` duplikat.
  - Total di `replay.event_revisions`: **`998` baris** (2 duplikat identik diabaikan secara idempoten).
- **Verifikasi revisi out-of-order (`us10004ddf`):**
  - Magnitudo aktif di `replay.events_current`: **`4,8`** (revisi lebih baru menang; revisi terlambat `4,5` tidak menimpa state aktif).
  - Jumlah baris riwayat di `replay.event_revisions`: **`3`** (`4,6`, `4,8`, `4,5`).
- **Isolasi produksi:**
  - `public.events_current` sebelum uji: `11.404`; sesudah uji: `11.404`.
  - Baris bertipe `replay` atau `synthetic` di skema `public`: **`0`**.
- **Latensi ingest-ke-API (`N = 994` kejadian unik, diukur dari stempel kirim producer hingga terlihat di `GET /api/v1/events?dataset=replay`):**
  - `p50`: **`1,893 detik`**
  - `p95`: **`3,063 detik`** (target PRD `<= 30 detik`)
  - `p99`: **`4,000 detik`**
  - `max`: **`5,200 detik`**
- **Idempotensi restart checkpoint:** Kedua job streaming (`magnitara-streaming-job` dan job replay) di-restart dengan checkpoint Spark yang sama; jumlah baris tetap identik (`public.events_current = 11.404`, `replay.events_current = 994`, `replay.event_revisions = 998`).

---

## 4. Jejak Memori 11 Layanan Aktif Bersamaan (`cgroup v2`)

Seluruh 11 container diukur langsung dari cgroup v2 (`memory.current`, `memory.swap.current`, `memory.peak`) pada profil `--profile full`:

| Container | `mem_limit` | RAM Saat Ini | Swap | RAM + Swap | Puncak (`memory.peak`) | Restart | OOM |
|---|---:|---:|---:|---:|---:|---:|---|
| `magnitara-airflow` | 1.280 MiB | 919,2 MiB | 0,0 MiB | 919,2 MiB | 1.096,7 MiB | 0 | Tidak |
| `magnitara-spark-worker` | 1.280 MiB | 43,2 MiB | 459,6 MiB | 502,8 MiB | 549,5 MiB | 0 | Tidak |
| `magnitara-kafka` | 768 MiB | 146,6 MiB | 287,9 MiB | 434,5 MiB | 478,8 MiB | 0 | Tidak |
| `magnitara-streaming-job` | 768 MiB | 96,8 MiB | 349,5 MiB | 446,3 MiB | 469,0 MiB | 0 | Tidak |
| `magnitara-spark-master` | 448 MiB | 24,0 MiB | 274,9 MiB | 298,9 MiB | 300,3 MiB | 0 | Tidak |
| `magnitara-grafana` | 256 MiB | 160,2 MiB | 16,8 MiB | 177,0 MiB | 256,9 MiB | 0 | Tidak |
| `magnitara-postgis` | 448 MiB | 48,1 MiB | 40,5 MiB | 88,6 MiB | 116,7 MiB | 0 | Tidak |
| `magnitara-prometheus` | 192 MiB | 93,9 MiB | 5,8 MiB | 99,7 MiB | 95,8 MiB | 0 | Tidak |
| `magnitara-api` | 256 MiB | 55,0 MiB | 0,0 MiB | 55,0 MiB | 58,9 MiB | 0 | Tidak |
| `magnitara-collector` | 128 MiB | 12,4 MiB | 14,7 MiB | 27,1 MiB | 52,5 MiB | 0 | Tidak |
| `magnitara-dashboard` | 96 MiB | 5,7 MiB | 7,5 MiB | 13,2 MiB | 16,8 MiB | 0 | Tidak |
| **Total (11 layanan)** | **5.920 MiB (`5,78 GiB`)** | **1,568 GiB** | **1,423 GiB** | **2,991 GiB** | **3,410 GiB** | **0** | **0/11** |

Bahkan apabila seluruh puncak memori individu (`sum_of_peaks = 3,410 GiB`) dijumlahkan secara konservatif, pemakaian tetap jauh di bawah target `6,0 GiB` pada host 11 GiB.

---

## 5. Observabilitas, Jalur Live, Airflow & E2E Container

- **Jalur Live Collector (`usgs_4.5_day`):** polling berkala sukses ke USGS (`last_success_at_utc` terisi, `consecutive_failures = 0`, `is_stale = false`, `data_age_seconds = 9-23 detik`). Collector otomatis memastikan topik Kafka (`magnitara.events.live`, `magnitara.events.quarantine`, `magnitara.events.replay`) tersedia saat inisialisasi.
- **Prometheus (`:9090`):** seluruh 3 target (`magnitara_api`, `magnitara_collector`, `prometheus`) berstatus `up`; metrik `magnitara_api_requests_total` dan `magnitara_collector_polls_total` ter-scrape aktif.
- **Grafana (`:3001`):** database sehat (`v11.3.1`), datasource Prometheus terhubung, dan dashboard operasional `magnitara-ops-v1` (*Magnitara Operational Health*) ter-provision otomatis terpisah dari dashboard analitik pengguna.
- **Airflow (`:8088`):** DAG `magnitara_batch_archive_pipeline` terbaca dengan `0` import errors.
- **Playwright E2E pada Dashboard Container Nginx (`http://127.0.0.1:3000`):**
  - Mode `Historis` (`2016-2026`): menampilkan `11.404` kejadian, rekonsiliasi `Cocok`, penanda garis putus-putus `Saat ini`, tanpa banner simulasi, `0` pageerror, `0` HTTP `>= 400`.
  - Mode `Live`: menampilkan status feed USGS aktif (`not_stale`), `0` pageerror, `0` HTTP `>= 400`.
  - Mode `Replay` (`?mode=replay`): menampilkan banner `SIMULASI: bukan data produksi` dan tepat `994` kejadian terisolasi (tanpa kebocoran `11.404` data produksi), `0` pageerror, `0` HTTP `>= 400`.
  - Viewport mobile `360x800`: menampilkan 4 tab navigasi bawah (`Monitoring`, `Wilayah`, `Tren`, `Tentang`), `0` overflow horizontal, `0` pageerror.

---

## 6. Temuan & Perbaikan Selama Uji Integrasi Tahap 5

1. **Memori minimum Spark UnifiedMemoryManager:** Spark 3.5.4 mewajibkan heap driver/executor minimal `471,86 MB`; konfigurasi `streaming-job` dan `spark-worker` dinaikkan ke `512m` (`SPARK_WORKER_MEMORY=1024m`) sambil mempertahankan total plafon 11 container di `5,78 GiB`.
2. **Inisialisasi topik Kafka awal:** Spark Structured Streaming gagal pada start dingin bila `magnitara.events.live` belum dibuat. `KafkaMessagePublisher` di `services/collector/collector.py` kini memastikan ketiga topik dibuat otomatis saat start.
3. **Middleware `TrustHosts` Laravel Rust pada `APP_ENV=production`:** `services/api/src/lib.rs` dikonfigurasi dengan `TRUSTED_HOSTS` default (`localhost,127.0.0.1,api,magnitara-api`) agar proxy Nginx dan scrape Prometheus `/metrics` berjalan aman di mode produksi.
4. **Efisiensi GeoJSON pada `magnitara-api`:** penggantian `Vec<serde_json::Value>` ke struct Rust terketik di `services/api/src/handlers.rs` memangkas latensi p95 GeoJSON penuh `5,8x` (`501,43 ms` -> `87,02 ms`) dan mencegah lonjakan memori saat browser memuat seluruh peta bersamaan dengan panel analitik.
