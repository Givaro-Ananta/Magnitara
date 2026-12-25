import React from "react";

export const AboutSection: React.FC = () => {
  return (
    <footer id="tentang-data" className="panel col-12 about-box" aria-label="Tentang data Magnitara">
      <h2 className="panel-title">Tentang Data</h2>
      <p style={{ margin: 0 }}>
        Magnitara menampilkan gempa M &ge; 4,5 yang tercatat di katalog USGS dalam kotak lintang
        -12&deg; sampai 8&deg;, bujur 94&deg; sampai 142&deg;, termasuk lepas pantai dan negara
        tetangga. Ini bukan prediksi, peringatan tsunami, atau informasi keselamatan. Jumlah
        catatan tidak sama dengan tingkat bahaya.
      </p>
      <div className="panel-sub" style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <span>
          Lapisan peta publik (basemap &amp; choropleth wilayah): Natural Earth 1:10m (Public
          Domain, Made with Natural Earth @ naturalearthdata.com), disajikan mandiri tanpa kunci
          API pihak ketiga.
        </span>
        <span>
          Geometri referensi klasifikasi backend: GADM v4.1 (EPSG:4326), 34 provinsi Indonesia
          (termasuk Papua dan Papua Barat sesuai pembagian GADM v4.1) serta 11 negara tetangga
          yang beririsan dengan kotak pencarian (hanya digunakan secara lokal di backend, tidak
          diredistribusikan pada lapisan peta publik).
        </span>
        <span>
          Klasifikasi wilayah dijalankan secara deterministik di backend menggunakan ST_Covers
          dengan prioritas Indonesia, lalu Negara tetangga, lalu urutan kode alfabetis. Nama
          place USGS tidak dipakai sebagai penentu pulau.
        </span>
        <span>
          Analisis pulau terdekat (opsional) dihitung khusus untuk episenter Lepas pantai
          menggunakan jarak geodetik WGS84 (ST_Distance PostGIS) terhadap poligon daratan
          Indonesia GADM v4.1 dan disajikan terpisah tanpa pernah melabeli gempa laut sebagai
          gempa daratan.
        </span>
      </div>
    </footer>
  );
};
