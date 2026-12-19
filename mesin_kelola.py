"""Pengelola output Niskala Putra (single-track: Layar = VO).

Kontrak keluaran tetap:

- ``02_kelola_konten/naskah_vo.txt``: teks bersih utuh siap VO, bebas
  frontmatter/heading/tag internal.
- ``02_kelola_konten/peta_produksi.json``: metadata produksi dengan
  ``judul_kerja``, ``slug_episode``, ``bahasa``, ``tema``,
  ``naskah_vo_utuh``, ``scene_video`` single-track (``teks_layar`` =
  ``narasi_vo``), ditambah ``audit_gaya`` berisi output ``audit_anti_ai()``.

Aturan gaya anti-AI diambil langsung dari MRD v0.2 Bagian 2 & 3 melalui
``src/audit_anti_ai.py``; tidak ada folder ``kartrid_aturan/`` baru. Tidak ada
fitur video/audio TTS/word-highlight/auto-stock di sini: hanya penyusunan
naskah dan metadata produksi.

Fungsi pembantu ``simpan_hasil_uji()`` dipakai tombol
"Simpan ke 02_kelola_konten/" pada UI Streamlit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

_AKAR_PROYEK = Path(__file__).resolve().parent
if str(_AKAR_PROYEK) not in sys.path:
    sys.path.insert(0, str(_AKAR_PROYEK))

from src.audit_anti_ai import audit_anti_ai, bersihkan_naskah, daftar_kalimat

try:  # tetap bisa dipakai untuk simpan_hasil_uji walau dependensi LLM belum ada
    from core_otak.otak_nalar import MODE_TULIS, jalankan_otak_lengkap
except Exception:  # pragma: no cover - fallback bila dependensi LLM belum terpasang
    MODE_TULIS = "tulis"
    jalankan_otak_lengkap = None  # type: ignore[assignment]

__all__ = [
    "FILE_RESEP",
    "FOLDER_KELOLA",
    "VERSI_MESIN",
    "ambil_rubrik_aktif",
    "ambil_tema_aktif",
    "buat_seed_unik",
    "buat_slug_episode",
    "kunci_gaya_visual",
    "main",
    "pilih_file_mentah",
    "simpan_hasil_uji",
    "sinkron_tema_ke_konfigurasi",
    "susun_peta_produksi",
    "tema_dari_rubrik",
]

FILE_RESEP = Path("resep_visual.json")
FOLDER_KELOLA = Path("02_kelola_konten")
VERSI_MESIN = "v7_series2_layered_papercut"
NAMA_NASKAH_VO = "naskah_vo.txt"
NAMA_PETA_PRODUKSI = "peta_produksi.json"

DAFTAR_MODE_MESIN = ("tulis", "parafrase_terarah")


def ambil_tema_aktif(tema_opsional: str | None = None) -> str:
    """Tema visual dipilih dari argumen, lalu resep, lalu fallback aman."""
    if tema_opsional:
        return str(tema_opsional).strip()
    if FILE_RESEP.exists():
        try:
            resep = json.loads(FILE_RESEP.read_text(encoding="utf-8"))
            tema = str(resep.get("tema_aktif", "")).strip()
            if tema:
                return tema
        except Exception:
            pass
    return "catatan_malam"


def ambil_rubrik_aktif(rubrik_opsional: str | None = None) -> str:
    if rubrik_opsional:
        return str(rubrik_opsional).strip().upper()
    if FILE_RESEP.exists():
        try:
            resep = json.loads(FILE_RESEP.read_text(encoding="utf-8"))
            rubrik = str(resep.get("rubrik_aktif", "")).strip().upper()
            if rubrik:
                return rubrik
        except Exception:
            pass
    return "CATATAN MALAM"


def tema_dari_rubrik(rubrik: str) -> str | None:
    if FILE_RESEP.exists():
        try:
            resep = json.loads(FILE_RESEP.read_text(encoding="utf-8"))
            tema = resep.get("peta_rubrik_tema", {}).get(str(rubrik).upper())
            if tema:
                return str(tema).strip()
        except Exception:
            pass
    return None


def sinkron_tema_ke_konfigurasi(rubrik: str, tema: str) -> None:
    """Jaga agar resep & pengaturan UI tidak menyimpan tema lama."""
    for file_target in (FILE_RESEP, FOLDER_KELOLA / "pengaturan_visual.json"):
        if not file_target.exists():
            continue
        try:
            isi = json.loads(file_target.read_text(encoding="utf-8"))
            if not isinstance(isi, dict):
                continue
            if file_target == FILE_RESEP:
                isi["rubrik_aktif"] = str(rubrik).upper()
                isi["tema_aktif"] = str(tema).strip()
            else:
                isi["rubrik"] = str(rubrik).upper()
            file_target.write_text(
                json.dumps(isi, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        except Exception:
            pass


def buat_slug_episode(judul: str, bahasa: str = "id") -> str:
    bersih = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(judul or "catatan").lower()).strip("_")
    dasar = (bersih or "catatan")[:32]
    return f"{dasar}_{bahasa}" if bahasa != "id" else dasar


def kunci_gaya_visual(deskripsi_subjek: str) -> str:
    subjek = str(deskripsi_subjek or "architectural steps and a quiet compass arc").strip().rstrip(".")
    return (
        f"Architectural organic paper-cut illustration of {subjek}, "
        "70% clean geometric blocks and straight lines combined with 30% smooth minimal bezier curves, "
        "4 layered craft-paper depths, soft top-left directional drop shadow (135 deg), "
        "subtle matte paper grain texture, wide clean negative space, "
        "strict palette #F6F3EC #E3DACB #5B7065 #C86D51 #232629, no text, no letters, no watermark"
    )


def buat_seed_unik(teks_kunci: str) -> int:
    digest = hashlib.sha256(teks_kunci.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 999999 + 1


def _jalankan_pipeline(
    bahan_mentah: str,
    path_kartrid: str | None,
    bahasa: str,
    mode: str,
):
    """Panggil pipeline Otak Nalar; fungsi modul bisa dipalsukan saat pengujian."""
    global jalankan_otak_lengkap
    if jalankan_otak_lengkap is None:
        from core_otak.otak_nalar import jalankan_otak_lengkap as fungsi

        jalankan_otak_lengkap = fungsi
    try:
        return jalankan_otak_lengkap(
            bahan_mentah=bahan_mentah,
            path_kartrid=path_kartrid,
            bahasa=bahasa,
            mode=mode,
        )
    except TypeError as exc:
        # Kompatibilitas pemanggil lama yang belum menerima argumen `mode`.
        if "mode" in str(exc) and "unexpected keyword" in str(exc):
            return jalankan_otak_lengkap(
                bahan_mentah=bahan_mentah,
                path_kartrid=path_kartrid,
                bahasa=bahasa,
            )
        raise


def pilih_file_mentah(nama_file_opsional: str | None) -> Path | None:
    folder_mentah = Path("01_bahan_mentah")
    folder_mentah.mkdir(parents=True, exist_ok=True)

    if nama_file_opsional:
        kandidat = Path(nama_file_opsional)
        if kandidat.exists():
            return kandidat
        kandidat_di_folder = folder_mentah / kandidat.name
        if kandidat_di_folder.exists():
            return kandidat_di_folder
        print(f"[ERROR] File yang diminta tidak ditemukan: {nama_file_opsional}")
        return None

    daftar_file = sorted(
        list(folder_mentah.glob("*.txt")) + list(folder_mentah.glob("*.md")),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    return daftar_file[0] if daftar_file else None


# ---------------------------------------------------------------------------
# Penyusun peta produksi & helper simpan untuk UI.
# ---------------------------------------------------------------------------


def _scene_dari_draf(draf, slug_episode: str) -> tuple[list[dict], list[str]]:
    """Susun scene_video single-track dari DrafProduksiVideo (layar = VO)."""
    daftar_scene: list[dict] = []
    daftar_teks_mentah: list[str] = []
    for idx, sc in enumerate(getattr(draf, "scene_video", []) or [], start=1):
        subjek = str(getattr(sc, "prompt_visual", "") or "").strip()
        kalimat_mentah = str(getattr(sc, "teks", "") or "").strip()
        kalimat_bersih = bersihkan_naskah(kalimat_mentah)
        kunci_broll_scene = [
            str(k).strip() for k in (getattr(sc, "kunci_broll", []) or []) if str(k).strip()
        ]
        daftar_teks_mentah.append(kalimat_mentah)
        daftar_scene.append(
            {
                "nomor": idx,
                "teks_layar": kalimat_bersih,
                "narasi_vo": kalimat_bersih,
                "prompt_visual": subjek,
                "prompt_visual_final": kunci_gaya_visual(subjek),
                "seed_visual": buat_seed_unik(f"{slug_episode}_scene_{idx}_{subjek}"),
                "kunci_broll": kunci_broll_scene,
                "file_broll": f"aset_broll/{slug_episode}/scene_{idx:02d}.mp4",
            }
        )
    return daftar_scene, daftar_teks_mentah


def _scene_dari_teks_bersih(teks_bersih: str, slug_episode: str) -> list[dict]:
    """Pecah teks bersih menjadi scene single-track per kalimat (tanpa LLM)."""
    kalimat = daftar_kalimat(teks_bersih)
    if not kalimat and str(teks_bersih or "").strip():
        kalimat = [str(teks_bersih).strip()]
    daftar_scene: list[dict] = []
    for idx, satu_kalimat in enumerate(kalimat, start=1):
        teks = satu_kalimat.strip()
        if not teks:
            continue
        daftar_scene.append(
            {
                "nomor": idx,
                "teks_layar": teks,
                "narasi_vo": teks,
                "prompt_visual": "",
                "prompt_visual_final": kunci_gaya_visual(""),
                "seed_visual": buat_seed_unik(f"{slug_episode}_scene_{idx}_"),
                "kunci_broll": [],
                "file_broll": f"aset_broll/{slug_episode}/scene_{idx:02d}.mp4",
            }
        )
    return daftar_scene


def susun_peta_produksi(
    *,
    judul_kerja: str,
    bahasa: str = "id",
    rubrik: str | None = None,
    tema: str | None = None,
    tesis: str = "",
    jangkar_benda: str = "",
    kunci_broll: list[str] | None = None,
    naskah_vo_utuh: str = "",
    audit_gaya: dict | None = None,
    scene_video: list[dict] | None = None,
    versi_mesin: str = VERSI_MESIN,
) -> dict:
    """Bangun dict peta produksi sesuai kontrak tetap (tanpa menulis berkas)."""
    judul = str(judul_kerja or "Naskah Tanpa Judul").strip() or "Naskah Tanpa Judul"
    bahasa_norm = str(bahasa or "id").strip().lower() or "id"
    slug_episode = buat_slug_episode(judul, bahasa_norm)
    rubrik_aktif = ambil_rubrik_aktif(rubrik) if rubrik else ambil_rubrik_aktif()
    tema_visual = (
        str(tema).strip()
        if tema
        else (tema_dari_rubrik(rubrik_aktif) or ambil_tema_aktif())
    )
    audit = (
        audit_gaya
        if isinstance(audit_gaya, dict) and "status" in audit_gaya
        else audit_anti_ai(naskah_vo_utuh)
    )
    naskah_bersih = (
        bersihkan_naskah(naskah_vo_utuh)
        if str(naskah_vo_utuh or "").strip()
        else str(audit.get("teks_bersih") or "")
    )
    return {
        "judul_kerja": judul,
        "slug_episode": slug_episode,
        "bahasa": bahasa_norm,
        "rubrik": rubrik_aktif,
        "tema": tema_visual,
        "versi_mesin": versi_mesin,
        "tesis": str(tesis or "").strip(),
        "jangkar_benda": str(jangkar_benda or "").strip(),
        "kunci_broll": [str(k).strip() for k in (kunci_broll or []) if str(k).strip()],
        "naskah_vo_utuh": naskah_bersih,
        "audit_gaya": audit,
        "scene_video": list(scene_video or []),
        "slide_carousel": [],
    }


def simpan_hasil_uji(
    teks: str,
    *,
    judul_kerja: str | None = None,
    bahasa: str | None = None,
    rubrik: str | None = None,
    tema: str | None = None,
    tesis: str | None = None,
    jangkar_benda: str | None = None,
    kunci_broll: list[str] | None = None,
    draf=None,
    inti=None,
    audit_gaya: dict | None = None,
    folder: str | Path = FOLDER_KELOLA,
    nama_naskah: str = NAMA_NASKAH_VO,
    nama_peta: str = NAMA_PETA_PRODUKSI,
) -> dict:
    """Tulis ``naskah_vo.txt`` dan ``peta_produksi.json`` ke folder kelola.

    Dipakai tombol "Simpan ke 02_kelola_konten/" pada UI. Bila ``draf`` hasil
    Otak Nalar diberikan, scene_video memakai metadata adegan tersebut; bila
    tidak, teks bersih dipecah per kalimat menjadi scene single-track
    (``teks_layar`` = ``narasi_vo``). Mengembalikan dict peta yang ditulis.
    """
    audit = (
        audit_gaya
        if isinstance(audit_gaya, dict) and "status" in audit_gaya
        else audit_anti_ai(teks)
    )
    teks_bersih = str(audit.get("teks_bersih") or "").strip()
    if not teks_bersih:
        teks_bersih = bersihkan_naskah(teks)
    metadata_dasar = {
        str(k): str(v)
        for k, v in (audit.get("metadata") or {}).items()
    }

    judul = (
        str(judul_kerja).strip()
        if judul_kerja and str(judul_kerja).strip()
        else ""
    )
    if not judul and draf is not None:
        judul = str(getattr(draf, "judul_kerja", "") or "").strip()
    if not judul and inti is not None:
        judul = str(getattr(inti, "judul_inti", "") or "").strip()
    if not judul:
        judul = str(metadata_dasar.get("judul", "") or "").strip()
    if not judul:
        judul = "Naskah Tanpa Judul"

    bahasa_norm = str(bahasa or "id").strip().lower() or "id"
    rubrik_aktif = (
        str(rubrik).strip().upper()
        if rubrik and str(rubrik).strip()
        else (metadata_dasar.get("rubrik") or None)
    )
    slug_episode = buat_slug_episode(judul, bahasa_norm)

    if draf is not None and getattr(draf, "scene_video", None):
        daftar_scene, _ = _scene_dari_draf(draf, slug_episode)
        naskah_dari_scene = " ".join(
            str(scene["narasi_vo"]) for scene in daftar_scene if scene["narasi_vo"]
        ).strip()
        naskah_bersih = teks_bersih or naskah_dari_scene
    else:
        naskah_bersih = teks_bersih
        daftar_scene = _scene_dari_teks_bersih(naskah_bersih, slug_episode)

    tesis_final = (
        str(tesis).strip()
        if tesis is not None
        else (str(getattr(inti, "tesis", "") or "").strip() if inti is not None else "")
    )
    jangkar_final = (
        str(jangkar_benda).strip()
        if jangkar_benda is not None
        else (
            str(getattr(inti, "jangkar_benda", "") or "").strip()
            if inti is not None
            else ""
        )
    )
    if kunci_broll is not None:
        kunci_final = [str(k).strip() for k in kunci_broll if str(k).strip()]
    elif inti is not None:
        kunci_final = [
            str(k).strip()
            for k in (getattr(inti, "kunci_broll", []) or [])
            if str(k).strip()
        ]
    else:
        kunci_final = []

    peta = susun_peta_produksi(
        judul_kerja=judul,
        bahasa=bahasa_norm,
        rubrik=rubrik_aktif,
        tema=tema,
        tesis=tesis_final,
        jangkar_benda=jangkar_final,
        kunci_broll=kunci_final,
        naskah_vo_utuh=naskah_bersih,
        audit_gaya=audit,
        scene_video=daftar_scene,
    )

    folder_kelola = Path(folder)
    folder_kelola.mkdir(parents=True, exist_ok=True)
    (folder_kelola / nama_naskah).write_text(
        peta["naskah_vo_utuh"], encoding="utf-8"
    )
    (folder_kelola / nama_peta).write_text(
        json.dumps(peta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    sinkron_tema_ke_konfigurasi(peta["rubrik"], peta["tema"])
    return peta


def _cetak_ringkasan_audit(audit_gaya: dict) -> None:
    temuan = list(audit_gaya.get("temuan_anti_ai") or [])
    for item in audit_gaya.get("kalimat_panjang") or []:
        pesan = str(item.get("pesan") or "").strip()
        if pesan:
            temuan.append(pesan)
    if temuan:
        print(f"     [PERLU REVISI] Audit gaya anti-AI: {len(temuan)} temuan")
        for pesan in temuan:
            print(f"       - {pesan}")
    else:
        print("     [OK] Audit gaya anti-AI: lolos")
    for item in (audit_gaya.get("kata_berulang") or [])[:5]:
        if isinstance(item, dict):
            print(f"     [INFO] Kata berulang: {item.get('kata')} ({item.get('jumlah')}x)")
    for item in audit_gaya.get("perlu_cek") or []:
        if isinstance(item, dict) and item.get("baris"):
            print(f"     [INFO] [perlu cek] di baris {item.get('baris')}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pengolah Naskah Video Niskala Putra (Single-Track, Aturan MRD v0.2)"
    )
    parser.add_argument("--file", type=str, default=None, help="Nama file spesifik di 01_bahan_mentah/")
    parser.add_argument("--lang", type=str, default="id", choices=["id", "en"], help="Bahasa output (id / en)")
    parser.add_argument(
        "--kartrid",
        type=str,
        default=None,
        help="Opsional: berkas aturan tambahan. Aturan MRD v0.2 Bagian 2 & 3 sudah tertanam.",
    )
    parser.add_argument("--tema", type=str, default=None, help="Timpa tema visual (mis. catatan_malam)")
    parser.add_argument(
        "--rubrik",
        type=str,
        default=None,
        help="Rubrik konten: FAKTA SUNYI / KEMBALI KE DIRI / CATATAN MALAM",
    )
    parser.add_argument(
        "--mode",
        type=str,
        default=MODE_TULIS,
        choices=list(DAFTAR_MODE_MESIN),
        help="Mode olah: 'tulis' (susun dari catatan) atau 'parafrase_terarah' (rapikan draf tanpa menambah makna).",
    )
    args = parser.parse_args()

    file_target = pilih_file_mentah(args.file)
    if not file_target:
        print("[ERROR] Tidak ada file .txt atau .md di folder 01_bahan_mentah/")
        return

    isi_jurnal = file_target.read_text(encoding="utf-8").strip()
    if not isi_jurnal:
        print(f"[ERROR] Isi file kosong: {file_target.name}")
        return

    print(
        f"=== OTAK NALAR NISKALA PUTRA (Single-Track) | Sumber: {file_target.name} "
        f"| Bahasa: {args.lang.upper()} | Mode: {args.mode} ==="
    )
    inti, draf = _jalankan_pipeline(
        isi_jurnal, args.kartrid, args.lang, args.mode
    )

    judul_kerja = str(getattr(draf, "judul_kerja", "") or "").strip() or file_target.stem
    rubrik_aktif = ambil_rubrik_aktif(args.rubrik)
    tema_visual = args.tema or tema_dari_rubrik(rubrik_aktif) or ambil_tema_aktif()
    slug_episode = buat_slug_episode(judul_kerja, args.lang)

    # Audit deterministik atas teks adegan mentah (masih membawa [perlu cek]
    # bila ada), lalu simpan naskah VO bersih + peta produksi.
    daftar_teks_mentah = [
        str(getattr(sc, "teks", "") or "").strip()
        for sc in (getattr(draf, "scene_video", []) or [])
        if str(getattr(sc, "teks", "") or "").strip()
    ]
    audit_gaya = audit_anti_ai("\n".join(daftar_teks_mentah))

    data_produksi = simpan_hasil_uji(
        "\n".join(daftar_teks_mentah),
        judul_kerja=judul_kerja,
        bahasa=args.lang,
        rubrik=rubrik_aktif,
        tema=tema_visual,
        draf=draf,
        inti=inti,
        audit_gaya=audit_gaya,
        folder=FOLDER_KELOLA,
    )

    print(f"\n[OK] Selesai! Peta produksi tersimpan untuk: '{data_produksi['judul_kerja']}' ({data_produksi['slug_episode']})")
    print(f"     Total adegan video: {len(data_produksi['scene_video'])} scene (Mode Single-Track: Layar = VO).")
    print(f"     Rubrik: {data_produksi['rubrik']} | Tema visual: {data_produksi['tema']}")
    print(f"     Tesis utama: {data_produksi['tesis']}")
    print(f"     Jangkar benda: {data_produksi['jangkar_benda']}")
    kunci_ep = data_produksi.get("kunci_broll") or []
    print(f"     Kunci B-roll episode: {', '.join(kunci_ep) if kunci_ep else '-'}")
    _cetak_ringkasan_audit(data_produksi["audit_gaya"])
    print(f"     Berkas: {FOLDER_KELOLA / NAMA_NASKAH_VO} & {FOLDER_KELOLA / NAMA_PETA_PRODUKSI}")


if __name__ == "__main__":
    main()
