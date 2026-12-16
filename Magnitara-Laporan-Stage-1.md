# Laporan aktual Tahap 1 | Magnitara
Tanggal pemeriksaan: 15 Desember 2026 (WIB).

## 1. Sampel dan bukti sumber
November 2024 dipilih sebagai satu bulan penuh dalam periode evaluasi PRD awal, bukan data yang mewakili distribusi 2016–2026.

- Start: 2024-11-01 00:00:00 UTC.
- End: 2024-11-30 23:59:59.999 UTC (batas inklusif USGS).
- Kotak: -12 sampai 8 lintang; 94 sampai 142 bujur. Bukan batas administratif Indonesia.
- Magnitudo >= 4.5; eventtype earthquake; urutan waktu naik.
- Query browser: metadata status 200, count 63, 63 fitur. Endpoint count independen: 63.
- Respons GeoJSON terlihat penuh di browser. Salinan teks dibekukan setelah direkonstruksi dari seluruh properti dan diverifikasi byte length (44.851) serta SHA-256 identik dengan teks browser.
- Waktu pengamatan tangkapan: 2026-12-15T16:17:11.230Z. Timestamp generated sumber: 1797351399000 (epoch ms). Header HTTP dan bytes transfer terkompresi tidak terekam.
- SHA-256 GeoJSON: `1bc45f8ded6e02998ddb833095349cbde20b7fd86017448847daf97003b7a4f2`
- Akses via Python urllib gagal DNS; tiga percobaan dengan backoff 1 dan 2 detik juga gagal. Lihat direct-download-attempt.log. Karena jalur browser berhasil menampilkan data, validasi offline tetap dapat dilakukan; keberhasilan unduhan HTTP programatis belum terbukti.

## 2. Audit data
| Pemeriksaan | Aktual |
|---|---:|
| Jumlah sumber (count) | 63 |
| Jumlah metadata dan fitur | 63 |
| Normalisasi valid | 63 |
| Karantina | 0 |
| ID unik | 63 |
| Duplikasi event ID | 0 |
| Duplikasi versi | 0 |
| Null di seluruh 12 field kontrak | 0 |
| Status reviewed | 63 |
| Rentang waktu pengamatan | 01 Nov 08:33:53.328 – 30 Nov 21:11:26.203 UTC |
| Hari dengan catatan | 26 dari 30 |
| Rata-rata per hari | 2.1 |
| Magnitudo (min/median/max) | 4.5 / 4.6 / 5.2 |
| Kedalaman km (min/median/max) | 10 / 48.061 / 517.961 |
| Rentang lintang | -9.4678 sampai 7.401 |
| Rentang bujur | 94.3751 sampai 139.9157 |
| Tipe magnitudo | mb: 58; mww: 5 |

Null properti mentah: tz 63; alert 62; mmi 62; felt 58; cdi 58. Seluruh 26 properti ada pada tiap fitur; null tidak diubah menjadi nol. Informasi intensity/alert bukan bagian dari kontrak utama. JSONL memakai null sebenarnya; CSV menampilkan field null sebagai kosong. Semua kejadian dipetakan ke kontrak dengan koordinat lon, lat, depth, serta event time, source update time, dan capture time terpisah. Mode diset batch.
 
## 3. Sebaran spasial bulanan
Grid persegi derajat, bukan grid berluas sama; origin di lintang -12 dan bujur 94. Sel kosong termasuk seluruh kotak pencarian, tidak hanya daratan Indonesia. Sisi atas/kanan terakhir mencakup batas maksimum kotak.

| Ukuran grid | Sel total | Sel terisi | Sel 0 | Sel 1 | Maksimum per sel |
|---|---:|---:|---:|---:|---:|
| 1° | 960 | 49 | 911 (94.90%) | 39 | 5 |
| 2° | 240 | 38 | 202 (84.17%) | 25 | 6 |
| 4° | 60 | 21 | 39 (65.00%) | 8 | 8 |

Jumlah tiap grid = 63. Sel 1° sangat tipis, sehingga jika analitik klaster diteruskan, gunakan baseline multi-tahun untuk menentukan ukuran grid/interval dan evaluasi sensitivitas (mulai dari 2° atau 4° sebagai kandidat, bukan pilihan final). Tidak ada catatan pada sel tidak membuktikan nihil gempa. Sampel ini digunakan untuk menguji pipa data, bukan untuk mengevaluasi metode atau menetapkan ambang dari holdout 2024.

## 4. Pengujian
12 unit/integrasi offline lulus, termasuk checksum, konversi timestamp/koordinat, null opsional, batas area, konservasi grid, audit ulang identik, kegagalan checksum/count, karantina fixture sintetis, tanggal leap year, bounded retry (mock), dan proteksi overwrite snapshot. Fixture sintetis hanya digunakan dalam tests dan tidak dicampur dengan katalog.

## 5. Perubahan lingkup
Pengguna memperluas periode 2016–2026 dan memilih klasifikasi pulau/kepulauan serta peringkat frekuensi. Count endpoint untuk 2016-01-01 hingga 2026-12-15 16:17:11.230 UTC dengan filter yang sama mengembalikan **11.402**. Ini belum merupakan jumlah gempa Indonesia berdasarkan batas poligon dan bukan hasil per pulau. Browser tidak diberikan izin mengunduh arsip CSV lengkap. Tahun 2026 belum genap. Tidak ada klaim pulau mana paling banyak sebelum arsip dan poligon tervalidasi. Lihat extended-count.json dan docs/scope-addendum.md.

## 6. Status penerimaan
- Lulus: satu bulan terambil via browser; jumlah cocok; schema valid; snapshot, timestamp, manifest, checksum dan grid tersimpan; analisis kualitas dapat direproduksi offline.
- Sebagian: unduhan otomatis, belum berhasil pada lingkungan lokal karena DNS. Retry teruji dengan mock dan kegagalan DNS nyata. Tidak mengklaim backfill operasional sukses.
- Belum diuji: arsip 2016–2026 lengkap; poligon pulau dan spatial join; hasil per wilayah; Airflow, Spark batch/Parquet dan PostGIS; Kafka/Spark streaming; replay/revisi dari riwayat nyata, API, peta, monitoring, benchmarking p95 dan RAM; integrasi BMKG (opsional, 403 pada uji PRD).
- Tidak ada kode repo banjir yang disalin. Semua 11 layanan tetap dalam rancangan awal.

Sumber: USGS Earthquake Catalog https://earthquake.usgs.gov/fdsnws/event/1/. URL query/count lengkap dan detail capture ada pada manifest serta file capture. Dataset terdiri dari gempa yang tercatat, bukan prediksi.
