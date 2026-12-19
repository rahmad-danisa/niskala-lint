# Niskala Putra — Mesin Naskah & Lab Konsistensi

Repositori ini berfokus pada **mesin naskah** dan **lab uji konsistensi
multi-naskah** untuk Niskala Putra. Pipeline video/audio lama tidak lagi
menjadi bagian alur aktif dan hanya diarsipkan di `arsip_video/`.

## Struktur

| Lokasi | Peran |
| --- | --- |
| `episodes/<id>/01_naskah.md` | Kontrak naskah per episode (frontmatter + isi). |
| `src/parser_naskah.py` | Mesin naskah Tahap 1: validasi frontmatter, pembersihan tag jeda, deteksi `[perlu cek]`, ekspor bacaan/subtitle. |
| `src/audit_konsistensi.py` | Audit banyak naskah lintas episode + penulis `laporan_audit.json` per episode. |
| `src/app_ui.py` | UI Streamlit ringkas: tempel naskah mentah, naskah bersih siap VO di kiri, audit anti-AI (MRD Bagian 2) & gaya di kanan. |
| `.streamlit/config.toml` | Konfigurasi UI: `toolbarMode = "minimal"` agar tombol Deploy bawaan tidak tampil. |
| `arsip_video/` | Arsip modul video/audio lama (`audio_prep.py`, `frame_svg.py`), tidak diimpor alur aktif. |

## Menjalankan

```powershell
# UI uji gaya & pembersih naskah
uv run streamlit run src/app_ui.py

# Audit CLI + tulis episodes/<id>/laporan_audit.json
uv run python src/audit_konsistensi.py episodes

# Audit tanpa menulis berkas
uv run python src/audit_konsistensi.py episodes --tanpa-tulis

# Mesin naskah
uv run python src/parser_naskah.py episodes/2026-12-20_batas-akal
```

Kebutuhan dependensi UI (`streamlit`, `pandas`) dikelola di `pyproject.toml` /
`uv.lock`. Tidak ada fitur video, audio TTS, word-highlight, atau auto-stock.
