# PRD | Magnitara v2

**Tanggal perubahan:** 16 Desember 2026 (revisi penutupan celah spesifikasi Tahap 2–5)  
**Fokus produk:** monitoring aktivitas gempa tercatat dan analitik klasifikasi geospasial dalam satu dashboard.  
**Status:** Tahap 1 tervalidasi secara offline pada sampel November 2024; arsitektur lengkap, backfill 2016–2026, poligon referensi, dan analitik seluruh periode belum diimplementasikan. Artefak Tahap 1 yang dirujuk di laporan (snapshot, manifest, log percobaan, 12 tes) perlu disinkronkan ke direktori repo kerja sebelum Tahap 2 dimulai.

## 1. Tujuan

Magnitara menggabungkan pemantauan katalog gempa yang diperbarui berkala dengan analisis historis 2016–2026 untuk menjawab:
- Gempa apa saja yang baru tercatat dan bagaimana data sumbernya diperbarui?
- Pulau atau kelompok kepulauan mana yang mencatat kejadian terbanyak?
- Bagaimana distribusi magnitudo dan kedalaman serta tren antarwilayah dan waktu?

Produk menampilkan kejadian yang sudah tercatat, bukan prediksi gempa, peringatan tsunami, informasi keselamatan operasional, atau estimasi korban. Frekuensi catatan tidak identik dengan tingkat bahaya, risiko, atau jumlah semua gempa yang sesungguhnya terjadi.

## 2. Data, kontrak ingest, dan keterbatasan

Sumber utama USGS FDSN (https://earthquake.usgs.gov/fdsnws/event/1/) untuk batch dan USGS GeoJSON Feed (https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php) untuk monitoring berkala.

- **Cakupan:** lintang -12° sampai 8°, bujur 94° sampai 142°, M ≥ 4,5, `eventtype=earthquake`.
- **Arsip target:** 1 Januari 2016 sampai waktu cutoff pengambilan pada 2026 (tahun terakhir parsial). Snapshot count pada 15 Desember 2026 16:17:11.230 UTC mengembalikan 11.402 catatan pada filter tersebut.
- **Sampel November 2024:** 63 fitur, 63 valid, nol duplikasi, nol karantina; 12 pengujian offline lulus.
- **Kendala akses lokal (prasyarat Tahap 2):** Data lengkap periode target belum tersedia secara lokal. Pengambilan HTTP Python sebelumnya gagal DNS; unduhan arsip lengkap via browser belum mendapat izin. Verifikasi konektivitas/DNS programatis ke `earthquake.usgs.gov` wajib diselesaikan terlebih dahulu karena berdampak langsung pada backfill Airflow dan Collector.
- **Strategi backfill batch:** Karena batas USGS FDSN 20.000 event per permintaan dan risiko timeout untuk rentang 11 tahun sekaligus, pengambilan arsip dipecah per partisi waktu (bulanan atau tahunan) dengan aturan batas waktu konsisten (mengingat `starttime` dan `endtime` USGS bersifat inklusif), *bounded retry*, serta verifikasi jumlah total terhadap endpoint count.
- **Strategi polling streaming:** Collector melakukan polling berkala pada feed USGS `4.5_day` (interval default 60 detik; dipilih dibanding `4.5_hour` agar tahan gangguan singkat hingga 24 jam tanpa kehilangan kejadian), lalu menerapkan filter kotak pencarian dan `eventtype=earthquake` yang identik dengan jalur batch.
- **BMKG:** opsional setelah aksesnya terverifikasi; tidak dicampur otomatis dengan katalog USGS.
- **Batasan wilayah kotak pencarian:** Kotak pencarian meliputi lepas pantai dan negara tetangga. Jumlah katalog total bukan jumlah khusus daratan Indonesia.

### Kontrak ingest & model versi
- **Kontrak 12 field inti (tetap):** `source`, `source_event_id`, `event_time_utc`, `source_updated_at`, `ingested_at_utc`, `lat`, `lon`, `depth_km`, `magnitude`, `magnitude_type`, `source_url`, `mode`.
- Pertahankan nilai `null` (jangan diubah menjadi `0`), karantina rekaman rusak/gagal validasi, dan simpan respons asli, filter, timestamp pengambilan, checksum, serta versi snapshot.
- Atribut pendukung non-klasifikasi dari payload USGS (seperti `place` dan `status` `automatic`/`reviewed`) tidak mengubah kontrak 12 field inti dan disimpan terpisah pada kolom atribut/JSONB sumber untuk konteks detail UI.
- **Riwayat versi vs status mutakhir:** Pisahkan penyimpanan PostGIS menjadi tabel riwayat *append-only* (`event_revisions`, kunci dedup `(source, source_event_id, source_updated_at)` dengan fallback `payload_hash` jika `source_updated_at` identik/null) dan tabel status mutakhir (`events_current`, kunci unik `(source, source_event_id)`).
- **Konsistensi dual-path (batch & streaming):** Kedua jalur wajib menulis ke `events_current` menggunakan aturan upsert yang sama: versi dengan `source_updated_at` terbaru menang (bukan berdasarkan `ingested_at_utc` terakhir). Revisi terlambat (*out-of-order*) boleh dicatat di `event_revisions` tanpa menimpa `events_current`.
- **Revisi keluar filter / penarikan event:** Jika event yang sempat masuk dengan M ≥ 4,5 direvisi USGS turun ke M < 4,5 atau berstatus `deleted`, statusnya ditandai secara eksplisit (`is_active` / `filter_eligible`) agar tidak ikut terhitung dalam agregat filter `M ≥ 4,5`, namun tetap dapat diaudit terhadap arsip FDSN.
- **Isolasi mode (`batch`, `live`, `replay`, `synthetic`):** Data uji (`replay`/`synthetic`) dipisahkan tegas dari katalog produksi (`batch`/`live`) pada topik Kafka dan schema/tabel PostGIS tersendiri sehingga mustahil tercampur ke angka produksi dashboard.

## 3. Dashboard pengguna

### 3.1 Monitoring (P0)
- Peta interaktif MapLibre dengan marker episenter dan legenda magnitudo; filter UTC/periode, wilayah, rentang magnitudo, dan kedalaman.
- **Rentang default & performa render:** Halaman awal menggunakan jendela default terukur (mis. 30 hari terakhir pada mode `live`, atau 1 tahun terakhir pada mode `historis`) disertai tombol cepat ke rentang penuh 2016–2026. Untuk tampilan ribuan hingga 11.402+ titik, gunakan clustering di MapLibre atau vector tiles (`ST_AsMVT`) dari PostGIS serta pagination pada daftar kejadian agar kueri peta tetap ≤ 1 detik.
- Statistik jumlah kejadian pada jendela aktif, magnitudo maksimum, kedalaman, serta daftar kejadian terbaru.
- Klik marker membuka detail event ID, waktu, magnitudo, magnitude type, kedalaman, waktu revisi terakhir, sumber, tautan USGS, serta konteks pendukung (`place`, `status`) bila tersedia.
- **Status feed & indikator `stale`:** Menampilkan waktu polling sukses terakhir, usia data, mode aktif (`live`/`historis`/`replay`, di mana mode `replay` hanya aktif melalui switcher eksplisit dengan banner penanda simulasi). Indikator `stale` menyala bila **tiga polling berturut-turut gagal ATAU usia sejak polling sukses terakhir melewati ambang (`> 3 × interval polling`)**, sehingga kondisi collector berhenti total tetap terdeteksi. `Live` tidak berarti pengukuran sensor instan.

### 3.2 Analitik klasifikasi (P0)
Panel dan peta berbagi filter yang sama dan membaca dari `events_current` yang sama. Perubahan rentang tanggal atau kategori memperbarui ringkasan, grafik, tabel, dan daftar kejadian secara konsisten.

- **Klasifikasi wilayah (deterministik, GADM v4.1 berversi):**
  - **Geometri referensi:** **GADM v4.1** (`EPSG:4326`) dalam paket versi beku ber-checksum, mencakup poligon level provinsi Indonesia (agar pulau-pulau kecil terjaga) serta poligon daratan seluruh negara tetangga yang beririsan dengan kotak `-12°..8°, 94°..142°` (Malaysia, Singapura, Brunei, Timor-Leste, Papua Nugini, Filipina selatan, Australia/Christmas Island, Palau, dan wilayah daratan lain yang masuk kotak).
  - **7 kelompok pulau/kepulauan Indonesia:** Pemetaan deterministik dari seluruh provinsi Indonesia pada GADM v4.1 ke kategori:
    - `Sumatra` (Aceh, Sumatera Utara, Sumatera Barat, Riau, Kepulauan Riau, Jambi, Sumatera Selatan, Kepulauan Bangka Belitung, Bengkulu, Lampung)
    - `Jawa` (Banten, DKI Jakarta, Jawa Barat, Jawa Tengah, DI Yogyakarta, Jawa Timur termasuk Madura)
    - `Kalimantan` (Kalimantan Barat, Kalimantan Tengah, Kalimantan Selatan, Kalimantan Timur, Kalimantan Utara)
    - `Sulawesi` (Sulawesi Utara, Gorontalo, Sulawesi Tengah, Sulawesi Barat, Sulawesi Selatan, Sulawesi Tenggara)
    - `Bali–Nusa Tenggara` (Bali, Nusa Tenggara Barat, Nusa Tenggara Timur)
    - `Maluku` (Maluku, Maluku Utara)
    - `Papua` (seluruh provinsi Papua pada file GADM v4.1 yang dibekukan; daftar ID/nama provinsi persis divalidasi dan dikunci dalam file pemetaan berversi sebelum Tahap 3)
  - **Kategori non-daratan Indonesia & fallback:**
    - `Negara tetangga`: episenter berada di dalam poligon daratan negara selain Indonesia pada kotak pencarian.
    - `Lepas pantai`: episenter valid di dalam kotak pencarian yang tidak beririsan dengan poligon daratan Indonesia maupun negara tetangga.
    - `Tidak terpetakan`: khusus *fallback* bila koordinat valid berada di luar cakupan referensi atau gagal diklasifikasikan oleh layanan geometri (rekaman dengan koordinat rusak/`null` tetap masuk karantina, bukan kategori ini).
  - **Aturan batas (tie-break):** Validasi seluruh geometri (bebas *self-intersection*) sebelum dipakai. Gunakan predikat spasial konsisten (`ST_Covers`) dengan prioritas deterministik (`Indonesia` → `Negara tetangga` → urutan kode wilayah alfabetis untuk garis batas yang berimpit) agar setiap kejadian unik masuk tepat satu kategori tanpa hitungan ganda.
  - **Catatan antarmuka untuk gempa lepas pantai:** Karena mayoritas gempa tektonik Indonesia terjadi di zona subduksi laut, UI wajib menjelaskan bahwa dominasi kategori `Lepas pantai` adalah wajar dan peringkat 7 kelompok wilayah hanya mewakili episenter daratan.
  - **Analisis pulau terdekat (P1 / opsional):** Tidak termasuk P0. Bila ditambahkan pada iterasi lanjutan, disajikan sebagai kolom/toggle terpisah dari klasifikasi daratan dengan ambang jarak geodetik/metrik yang teruji, dan tidak pernah menyebut episenter lepas pantai sebagai gempa daratan.
- **Peringkat wilayah:** Jumlah kejadian, proporsi dari total filter, dan tren jumlah per tahun. Total seluruh kategori harus persis sama dengan total kejadian unik dari filter yang sama apabila semua kategori dicakup.
- **Klasifikasi magnitudo:** Band deskriptif sesuai cakupan katalog: `4,5–<5,0`; `5,0–<6,0`; `6,0–<7,0`; `≥7,0`. Ini bukan kelas kerusakan atau risiko.
- **Klasifikasi kedalaman:** Band deskriptif `dangkal (<70 km)`, `menengah (70–<300 km)`, `dalam (≥300 km)`, dan `tidak diketahui` bila `depth_km` adalah `null`. Pertahankan nilai mentah dan beri flag `is_depth_extreme` untuk nilai di luar rentang wajar (`depth_km < 0` atau `depth_km > 700 km`). Nilai `depth_km < 0` yang valid dari USGS tetap dipertahankan mentah, diflag ekstrem, dan masuk band `dangkal (<70 km)` (bukan diubah ke `0` atau dikarantina).
- **Tren:** Grafik tahunan dan bulanan; tandai tahun 2026 parsial beserta timestamp cutoff, jangan membandingkan periode parsial secara diam-diam dengan satu tahun penuh.
- **Grid historis (sekunder):** Lapisan tambahan untuk eksplorasi distribusi spasial; bandingkan kandidat ukuran grid (mis. `2°` dan `4°`) berdasarkan tingkat kepadatan/sparsity sel pada arsip multi-tahun. Lapisan ini sekunder terhadap klasifikasi wilayah.

Jangan menggunakan nama `place` USGS sebagai satu-satunya penentu pulau.

### 3.3 Batas metode analitik
Klasifikasi lokasi dilakukan deterministik berdasarkan geometri, bukan *supervised machine learning*. DBSCAN atau metode klaster spasial-temporal dapat ditambahkan sebagai eksperimen opsional untuk mengelompokkan kejadian yang sudah tercatat jika data memadai. Tidak ada klaim prediksi atau evaluasi akurasi risiko tanpa label independen.

## 4. Arsitektur 11 layanan (tetap)

Jalur streaming:  
`USGS feed (4.5_day) → Collector → Kafka KRaft → Spark Structured Streaming → PostgreSQL/PostGIS → Laravel Rust API → MapLibre Dashboard`

Jalur batch:  
`USGS FDSN → Airflow → Spark batch → Parquet → PostGIS → Laravel Rust API → Dashboard historis/klasifikasi`

Replay producer dari arsip menggunakan namespace terpisah. Klasifikasi batch dan streaming memakai poligon GADM v4.1 serta aturan kategori dengan versi sama.

- **Strategi agregasi PostGIS:** Grafik, ringkasan, dan peringkat dilayani melalui **query agregasi langsung berindeks** pada `events_current` (indeks komposit waktu/wilayah/magnitudo/kedalaman + indeks spasial GIST) untuk menjamin konsistensi instan antara streaming, peta Monitoring, dan panel Analitik pada skala dataset ~11.402+ baris. Tabel ringkasan atau *materialized view* hanya ditambahkan apabila hasil benchmark menunjukkan kebutuhan nyata, dengan strategi refresh yang tetap memenuhi konsistensi panel dan SLA.
- **Layanan API (Laravel Rust, publik *read-only*):** Menggunakan **Laravel Rust** (`laravel-rust`, di atas Axum + Tokio, feature `database-postgres`, raw SQL/PostGIS) menggantikan FastAPI untuk efisiensi memori dan kapasitas request *high traffic*. Karena `laravel-rust` berstatus *public beta* (pre-1.0, membutuhkan Rust ≥ 1.99), versi dependensi wajib dikunci ketat (`Cargo.lock`) dan dikemas sebagai binary ringan lewat *multi-stage* Docker build. Endpoint minimal:
  - `GET /api/v1/events` (fitur peta/daftar berfilter dengan pagination atau clustering/MVT)
  - `GET /api/v1/events/{source}/{source_event_id}` (detail dan riwayat revisi)
  - `GET /api/v1/analytics/summary`, `/analytics/regions`, `/analytics/distributions`, `/analytics/trends`
  - `GET /api/v1/feed-status` (waktu polling sukses terakhir, usia data, mode, status `stale`)
  - `GET /health` dan `/metrics` (observabilitas; endpoint operasional/replay tidak diekspos publik)
- **Observabilitas:** Prometheus dan Grafana memantau kesehatan 11 layanan, lag, usia feed, karantina, duplikasi, durasi batch, serta penggunaan memori container. Dashboard analitik pengguna terpisah dari Grafana operasional.
- **Batasan resource lokal (host target 11 GiB RAM, 12 CPU):** Seluruh 11 layanan wajib memiliki `mem_limit` eksplisit dan tuning heap JVM (`Kafka`, `Spark`, `Streaming job`) dengan target total pemakaian memori **≤ 6,0 GiB RAM** saat ke-11 layanan berjalan bersamaan tanpa OOM. Gunakan Docker Compose *profiles* (`core`, `streaming`, `batch`, `observability`) untuk memudahkan pengembangan bertahap, dengan seluruh 11 layanan aktif penuh saat uji integrasi dan demo.

1. Collector
2. Kafka KRaft
3. Spark master
4. Spark worker
5. Streaming job
6. Airflow standalone untuk pengembangan
7. PostgreSQL/PostGIS
8. Laravel Rust API
9. Dashboard MapLibre
10. Prometheus
11. Grafana

Jangan menyalin kode, DAG, UI, atau diagram dari repo `Analisis-Prediksi-Banjir`. Repo tersebut hanya pembanding skala arsitektur.

## 5. Kriteria penerimaan

| Kebutuhan | Kriteria lulus |
|---|---|
| Ingest batch | Akses programatis terverifikasi; count sumber, metadata, dan kueri per partisi sesuai; pengulangan tidak menggandakan versi; metadata, versi snapshot, serta checksum terlacak. |
| Streaming & konsistensi dual-path | Polling `4.5_day` dan filter kotak identik dengan batch; duplikasi tidak menambah versi identik; revisi terlambat tidak menimpa `events_current`; re-run batch tidak menimpa revisi streaming lebih baru; revisi turun `< 4,5`/deleted terkelola; restart dengan checkpoint tidak menggandakan data. |
| Monitoring | Marker, daftar, dan ringkasan konsisten; jendela default, filter, dan detail sumber berjalan; status `stale` muncul bila 3 polling berturut-turut gagal atau usia polling sukses terakhir melewati ambang. |
| Klasifikasi spasial | Geometri GADM v4.1 valid (bebas *self-intersection*), ber-checksum, dan berversi; pemetaan provinsi Indonesia + negara tetangga terdokumentasi; tes titik dalam, batas (tie-break), pulau kecil, lepas pantai, negara tetangga, dan tak terpetakan lulus; tidak ada hitungan ganda; hasil batch dan streaming identik. |
| Analitik | Semua kategori direkonsiliasi persis dengan total unik `events_current`; ranking benar untuk setiap kombinasi filter; tahun 2026 parsial + cutoff dilabeli; flag kedalaman ekstrem tercatat tanpa mengubah nilai mentah; dominasi lepas pantai dijelaskan di UI; tidak mengklaim risiko/prediksi gempa. |
| Replay & observabilitas | Uji revisi dan stres memakai namespace `replay`/`synthetic` terisolasi (terverifikasi tidak bocor ke produksi); lag, umur feed, karantina, duplikasi, durasi batch, dan penggunaan RAM container tercatat di Prometheus/Grafana. |
| Target rekayasa (belum diukur) | `p95 ingest-ke-API ≤ 30 detik` (diukur dari payload diterima Collector hingga terlihat di Laravel Rust API pada uji replay minimal 1.000 event @ 10 event/detik); `p95 kueri peta & agregasi ≤ 1 detik` pada dataset penuh dengan indeks PostGIS; nol duplikasi pada `events_current`; total RAM 11 layanan aktif `≤ 6,0 GiB` tanpa OOM pada host 11 GiB. |

## 6. Urutan pelaksanaan
0. **Sinkronisasi artefak Tahap 1 & uji akses jaringan:** Pastikan snapshot, manifest, dan 12 tes Tahap 1 tersedia di repo kerja, lalu verifikasi/perbaiki akses DNS programatis ke `earthquake.usgs.gov`.
1. Sampel dan kualitas data — selesai secara offline; jalur unduhan programatis masih perlu lulus verifikasi.
2. Backfill arsip 2016–2026 berpartisi dan kontrak batch; unduh, validasi, dan bekukan geometri **GADM v4.1** beserta file pemetaan provinsi/negara tetangga berversi. Bekukan snapshot terlebih dahulu.
3. Skema PostGIS (`event_revisions` + `events_current`), klasifikasi spasial deterministik, serta query agregasi berindeks; tes konservasi jumlah, pulau kecil, dan pengecekan kasus batas.
4. Streaming Kafka/Spark (`4.5_day` collector) dan rekonsiliasi state terbaru; Laravel Rust API *read-only* dan dashboard MapLibre dengan monitoring + analitik klasifikasi terintegrasi.
5. Replay terisolasi, observabilitas Prometheus/Grafana, benchmark p95 & budget RAM 11 layanan, pengujian end-to-end, dokumentasi, dan demo portofolio.

Belum ada peringkat pulau aktual sebelum arsip dan poligon berhasil diproses. PRD ini memperjelas keputusan produk, bukan laporan hasil implementasi.
