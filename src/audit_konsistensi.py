"""Audit konsistensi naskah Niskala Putra lintas episode.

Modul ini memakai kontrak ``episodes/<id>/01_naskah.md`` dan API
``parser_naskah`` tanpa mengubah perilaku intinya:

- memuat banyak naskah episode dari folder ``episodes/``;
- menghitung metrik naskah per episode (paragraf, kalimat, kata, kata kunci,
  tag jeda, estimasi waktu baca, dan sidik konten);
- membandingkan metadata, kosakata, serta kalimat berulang antar episode;
- menyimpan laporan audit per episode ke
  ``episodes/<id>/laporan_audit.json``.

Modul ini sengaja hanya memakai pustaka standar: tidak ada audio, video,
TTS, atau render apa pun. UI Streamlit/pandas ada di ``src/app_ui.py``.

Contoh pemakaian:
    python src/audit_konsistensi.py episodes
    python src/audit_konsistensi.py episodes --tanpa-tulis
    python src/audit_konsistensi.py episodes --json --tanpa-tulis
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

try:  # dipakai sebagai paket (src.audit_konsistensi) maupun skrip langsung
    from .parser_naskah import Episode, NaskahError, ekspor_teks, muat_episode
except ImportError:  # pragma: no cover - jalur eksekusi `python src/audit_konsistensi.py`
    from parser_naskah import Episode, NaskahError, ekspor_teks, muat_episode

__all__ = [
    "NAMA_LAPORAN",
    "NAMA_NASKAH",
    "VERSI_SKEMA",
    "AuditError",
    "HasilAudit",
    "audit_banyak_episode",
    "audit_episode",
    "audit_folder",
    "format_laporan_teks",
    "ke_dict",
    "laporan_episode",
    "main",
    "muat_banyak_episode",
    "tulis_laporan_per_episode",
]

VERSI_SKEMA = 1
SUMBER = "src/audit_konsistensi.py"
NAMA_LAPORAN = "laporan_audit.json"
NAMA_NASKAH = "01_naskah.md"

AMBANG_KATA_KUNCI = 4
AMBANG_KATA_KALIMAT_BERULANG = 5
KECEPATAN_BACA_KATA_PER_MENIT = 200

POLA_TAG_JEDA = re.compile(r"\[\s*jeda\b[^\]\r\n]*\]", re.IGNORECASE)
POLA_KATA = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
POLA_BUKAN_KATA = re.compile(r"[^\w\s]+", re.UNICODE)
POLA_EPISODE_ID = re.compile(r"^NP-\d{4}-\d{3}$")

# Kata fungsi umum bahasa Indonesia yang tidak dijadikan kata kunci.
KATA_UMUM = frozenset(
    """
    ada adalah agar akan aku anda apa apakah atas atau bagaimana bagi bahwa
    banyak beberapa belum benar berapa bila bisa boleh bukan cara dalam dan
    dapat dari daripada demikian dengan di dia harus hal hanya ini itu jadi
    jika juga kalau kami kamu kan karena kata ke kepada ketika kita lagi lain
    lalu lebih maka masih maupun melainkan mereka mengapa menjadi menurut
    meski namun oleh pada para pasti per perlu saat saja sama sambil sampai
    sangat saya sebagai sebelum sedang sehingga sejak sekali selama seluruh
    semua sendiri seperti serta setelah setiap supaya tanpa tapi telah
    tentang tersebut tetapi tidak untuk yaitu yakni yang
    """.split()
)


class AuditError(ValueError):
    """Kesalahan saat memuat atau mengaudit kumpulan naskah."""


@dataclass
class HasilAudit:
    """Hasil audit konsistensi untuk sekumpulan episode."""

    folder_sumber: Path
    episode: list[dict]
    pasangan: list[dict]
    kalimat_berulang: list[dict]
    galat: list[dict]
    ringkasan: dict
    lokasi_episode: dict[str, Path] = field(default_factory=dict)

    @property
    def label_episode(self) -> list[str]:
        return [item["folder"] for item in self.episode]


def _kata(teks: str) -> list[str]:
    return POLA_KATA.findall(teks.lower())


def _normal_kalimat(teks: str) -> str:
    return " ".join(POLA_BUKAN_KATA.sub(" ", teks.lower()).split())


def _sidik_konten(teks: str) -> str:
    normal = " ".join(teks.lower().split())
    return hashlib.sha256(normal.encode("utf-8")).hexdigest()


def _tambah_peringatan(
    daftar: list[dict], kode: str, tingkat: str, pesan: str
) -> None:
    daftar.append({"kode": kode, "tingkat": tingkat, "pesan": pesan})


def _status_naskah(peringatan: Sequence[dict]) -> str:
    if any(item["tingkat"] in ("galat", "peringatan") for item in peringatan):
        return "perlu_revisi"
    return "siap"


def _audit_satu(
    episode: Episode,
) -> tuple[dict, set[str], dict[str, int], dict[str, str]]:
    """Audit satu episode tanpa perbandingan lintas episode."""
    bacaan = ekspor_teks(episode, "bacaan").strip()
    subtitle = ekspor_teks(episode, "subtitle").strip()
    paragraf = [bagian.strip() for bagian in bacaan.split("\n\n") if bagian.strip()]
    kalimat = [baris.strip() for baris in subtitle.splitlines() if baris.strip()]
    kata = _kata(bacaan)

    frekuensi = Counter(
        kata_ for kata_ in kata
        if len(kata_) >= AMBANG_KATA_KUNCI and kata_ not in KATA_UMUM
    )
    if not frekuensi:
        frekuensi = Counter(kata_ for kata_ in kata if len(kata_) >= 3)
    kata_kunci = [
        {"kata": kata_, "jumlah": jumlah}
        for kata_, jumlah in sorted(
            frekuensi.items(), key=lambda item: (-item[1], item[0])
        )[:6]
    ]

    peta_kalimat: dict[str, str] = {}
    hitung_kalimat: dict[str, int] = {}
    for satu_kalimat in kalimat:
        normal = _normal_kalimat(satu_kalimat)
        if not normal or len(normal.split()) < AMBANG_KATA_KALIMAT_BERULANG:
            continue
        peta_kalimat.setdefault(normal, satu_kalimat)
        hitung_kalimat[normal] = hitung_kalimat.get(normal, 0) + 1

    kalimat_ganda_internal = [
        {"kalimat": peta_kalimat[normal], "jumlah": jumlah}
        for normal, jumlah in sorted(
            hitung_kalimat.items(), key=lambda item: (-item[1], item[0])
        )
        if jumlah > 1
    ]

    peringatan: list[dict] = []
    for masalah in episode.masalah_metadata:
        _tambah_peringatan(
            peringatan, "metadata_tidak_valid", "galat", masalah
        )
    for temuan in episode.temuan_perlu_cek:
        _tambah_peringatan(
            peringatan,
            "perlu_cek",
            "peringatan",
            f"Baris {temuan.baris}: {temuan.potongan}",
        )
    if not paragraf or not kalimat:
        _tambah_peringatan(
            peringatan,
            "naskah_kosong",
            "galat",
            "Naskah tidak memiliki paragraf/kalimat yang bisa diaudit.",
        )
    for item in kalimat_ganda_internal:
        _tambah_peringatan(
            peringatan,
            "kalimat_ganda_internal",
            "peringatan",
            (
                f"Kalimat yang sama muncul {item['jumlah']}x di episode ini: "
                f"{item['kalimat']}"
            ),
        )

    metrik = {
        "jumlah_paragraf": len(paragraf),
        "jumlah_kalimat": len(kalimat),
        "jumlah_kata": len(kata),
        "jumlah_kata_unik": len(set(kata)),
        "jumlah_karakter": len(bacaan),
        "jumlah_karakter_tanpa_spasi": len(re.sub(r"\s+", "", bacaan)),
        "rata_kata_per_kalimat": (
            round(len(kata) / len(kalimat), 1) if kalimat else 0.0
        ),
        "rata_kalimat_per_paragraf": (
            round(len(kalimat) / len(paragraf), 1) if paragraf else 0.0
        ),
        "estimasi_baca_detik": (
            round(len(kata) / KECEPATAN_BACA_KATA_PER_MENIT * 60)
            if kata
            else 0
        ),
        "jumlah_tag_jeda": len(POLA_TAG_JEDA.findall(episode.isi)),
        "kalimat_pembuka": kalimat[0] if kalimat else "",
        "kalimat_penutup": kalimat[-1] if kalimat else "",
        "kata_kunci": kata_kunci,
        "sidik_konten": _sidik_konten(bacaan),
    }

    data = {
        "folder": episode.folder.name,
        "naskah": episode.naskah.name,
        "episode_id": episode.metadata.get("episode_id", "").strip(),
        "judul": episode.metadata.get("judul", "").strip(),
        "format": episode.metadata.get("format", "").strip(),
        "rubrik": episode.metadata.get("rubrik", "").strip(),
        "mode_subtitle": episode.metadata.get("mode_subtitle", "").strip(),
        "metadata": dict(episode.metadata),
        "masalah_metadata": list(episode.masalah_metadata),
        "temuan_perlu_cek": [
            {"baris": temuan.baris, "potongan": temuan.potongan}
            for temuan in episode.temuan_perlu_cek
        ],
        "status_naskah": _status_naskah(peringatan),
        "peringatan": peringatan,
        "metrik": metrik,
    }
    token_konten = {
        kata_ for kata_ in kata
        if len(kata_) >= 4 and kata_ not in KATA_UMUM
    }
    return data, token_konten, hitung_kalimat, peta_kalimat


def audit_episode(episode: Episode) -> dict:
    """Audit satu episode tanpa konteks episode lain."""
    data, _, _, _ = _audit_satu(episode)
    return data


def muat_banyak_episode(
    folder_episodes: str | Path,
) -> tuple[list[Episode], list[dict]]:
    """Muat semua episode di bawah sebuah folder naskah.

    ``folder_episodes`` boleh berupa:
    - folder induk ``episodes/`` yang berisi subfolder episode;
    - satu folder episode yang langsung berisi ``01_naskah.md``; atau
    - berkas naskah ``01_naskah.md``.

    Mengembalikan ``(daftar_episode, daftar_galat)``. Satu folder yang gagal
    dimuat tidak menghentikan pemuatan episode lain.
    """
    root = Path(folder_episodes)
    if not root.exists():
        raise AuditError(f"Folder naskah tidak ditemukan: {root}")

    daftar: list[Episode] = []
    galat: list[dict] = []

    if root.is_file():
        try:
            daftar.append(muat_episode(root))
        except (NaskahError, OSError) as exc:
            galat.append({"folder": root.parent.name, "pesan": str(exc)})
        return daftar, galat

    if (root / NAMA_NASKAH).is_file():
        try:
            daftar.append(muat_episode(root))
        except (NaskahError, OSError) as exc:
            galat.append({"folder": root.name, "pesan": str(exc)})
        return daftar, galat

    folder_anak = sorted(
        (
            path
            for path in root.iterdir()
            if path.is_dir()
            and not path.name.startswith(".")
            and path.name != "__pycache__"
        ),
        key=lambda path: path.name,
    )
    for folder in folder_anak:
        if not (folder / NAMA_NASKAH).is_file():
            galat.append(
                {
                    "folder": folder.name,
                    "pesan": f"{NAMA_NASKAH} tidak ditemukan.",
                }
            )
            continue
        try:
            daftar.append(muat_episode(folder))
        except (NaskahError, OSError) as exc:
            galat.append({"folder": folder.name, "pesan": str(exc)})

    return daftar, galat


def _statistik(nilai: Sequence[int]) -> dict:
    if not nilai:
        return {"min": 0, "maks": 0, "median": 0, "rata_rata": 0.0}
    return {
        "min": min(nilai),
        "maks": max(nilai),
        "median": round(statistics.median(nilai), 1),
        "rata_rata": round(statistics.mean(nilai), 1),
    }


def _format_distribusi(distribusi: dict[str, int]) -> str:
    if not distribusi:
        return "(tidak ada)"
    return ", ".join(f"{kunci}={distribusi[kunci]}" for kunci in sorted(distribusi))


def _grup_ganda(peta: dict[str, dict]) -> list[dict]:
    return sorted(
        (item for item in peta.values() if len(item["episode"]) > 1),
        key=lambda item: item["episode"],
    )


def audit_banyak_episode(
    daftar_episode: Sequence[Episode],
    galat: Iterable[dict] = (),
    folder_sumber: str | Path | None = None,
) -> HasilAudit:
    """Audit dan bandingkan beberapa episode sekaligus."""
    daftar = sorted(daftar_episode, key=lambda episode: episode.folder.name)
    galat_list = [dict(item) for item in galat]

    data_episode: list[dict] = []
    lokasi_episode: dict[str, Path] = {}
    token_episode: dict[str, set[str]] = {}
    kalimat_episode: dict[str, dict[str, int]] = {}
    semua_kalimat: dict[str, dict[str, int]] = {}
    tampilan_kalimat: dict[str, str] = {}

    for episode in daftar:
        label = episode.folder.name
        if label in lokasi_episode:
            raise AuditError(f"Label episode ganda: {label!r}")
        data, token, hitung_kalimat, peta_kalimat = _audit_satu(episode)
        data_episode.append(data)
        lokasi_episode[label] = episode.folder
        token_episode[label] = token
        kalimat_episode[label] = hitung_kalimat
        tampilan_kalimat.update(peta_kalimat)
        for normal, jumlah in hitung_kalimat.items():
            semua_kalimat.setdefault(normal, {})[label] = jumlah

    peta_id: dict[str, dict] = {}
    peta_judul: dict[str, dict] = {}
    peta_konten: dict[str, list[str]] = {}
    distribusi_format: Counter[str] = Counter()
    distribusi_rubrik: Counter[str] = Counter()
    distribusi_mode: Counter[str] = Counter()

    for data in data_episode:
        label = data["folder"]
        kunci_id = data["episode_id"].casefold()
        if kunci_id:
            grup = peta_id.setdefault(
                kunci_id, {"nilai": data["episode_id"], "episode": []}
            )
            grup["episode"].append(label)
        kunci_judul = " ".join(data["judul"].casefold().split())
        if kunci_judul:
            grup = peta_judul.setdefault(
                kunci_judul, {"nilai": data["judul"], "episode": []}
            )
            grup["episode"].append(label)
        peta_konten.setdefault(data["metrik"]["sidik_konten"], []).append(label)
        distribusi_format[data["format"] or "(kosong)"] += 1
        distribusi_rubrik[data["rubrik"] or "(kosong)"] += 1
        distribusi_mode[data["mode_subtitle"] or "(kosong)"] += 1

    episode_id_ganda = _grup_ganda(peta_id)
    judul_ganda = _grup_ganda(peta_judul)
    konten_identik = sorted(
        (
            {"nilai": sidik, "episode": sorted(labels)}
            for sidik, labels in peta_konten.items()
            if len(labels) > 1
        ),
        key=lambda item: item["episode"],
    )

    ep_by_label = {data["folder"]: data for data in data_episode}

    for grup in episode_id_ganda:
        for label in grup["episode"]:
            lain = [x for x in grup["episode"] if x != label]
            _tambah_peringatan(
                ep_by_label[label]["peringatan"],
                "episode_id_ganda",
                "galat",
                (
                    f"episode_id {grup['nilai']!r} juga dipakai oleh: "
                    f"{', '.join(lain)}."
                ),
            )
    for grup in judul_ganda:
        for label in grup["episode"]:
            lain = [x for x in grup["episode"] if x != label]
            _tambah_peringatan(
                ep_by_label[label]["peringatan"],
                "judul_ganda",
                "peringatan",
                f"Judul {grup['nilai']!r} juga dipakai oleh: {', '.join(lain)}.",
            )
    for grup in konten_identik:
        for label in grup["episode"]:
            lain = [x for x in grup["episode"] if x != label]
            _tambah_peringatan(
                ep_by_label[label]["peringatan"],
                "konten_identik",
                "galat",
                f"Konten naskah identik dengan episode: {', '.join(lain)}.",
            )

    kalimat_berulang: list[dict] = []
    for normal in sorted(semua_kalimat):
        per_episode = semua_kalimat[normal]
        if len(per_episode) >= 2:
            kalimat_berulang.append(
                {
                    "kalimat": tampilan_kalimat[normal],
                    "episode": sorted(per_episode),
                    "jumlah_kemunculan": {
                        label: per_episode[label] for label in sorted(per_episode)
                    },
                }
            )
    kalimat_berulang.sort(
        key=lambda item: (-len(item["episode"]), item["kalimat"].casefold())
    )
    for data in data_episode:
        label = data["folder"]
        jumlah_terkait = sum(
            1 for item in kalimat_berulang if label in item["episode"]
        )
        if jumlah_terkait:
            _tambah_peringatan(
                data["peringatan"],
                "kalimat_berulang_lintas_episode",
                "peringatan",
                f"{jumlah_terkait} kalimat juga muncul di episode lain.",
            )

    label_urut = [data["folder"] for data in data_episode]
    pasangan: list[dict] = []
    for indeks, label_a in enumerate(label_urut):
        for label_b in label_urut[indeks + 1 :]:
            irisan = token_episode[label_a] & token_episode[label_b]
            gabungan = token_episode[label_a] | token_episode[label_b]
            kalimat_sama = sum(
                1
                for normal in kalimat_episode[label_a]
                if normal in kalimat_episode[label_b]
            )
            pasangan.append(
                {
                    "a": label_a,
                    "b": label_b,
                    "kemiripan_leksikal": (
                        round(len(irisan) / len(gabungan), 3) if gabungan else 0.0
                    ),
                    "kata_bersama": len(irisan),
                    "contoh_kata_bersama": sorted(irisan)[:20],
                    "kalimat_sama": kalimat_sama,
                }
            )

    jumlah_cocok_pola = sum(
        1 for data in data_episode if POLA_EPISODE_ID.match(data["episode_id"])
    )
    if 0 < jumlah_cocok_pola < len(data_episode):
        for data in data_episode:
            if data["episode_id"] and not POLA_EPISODE_ID.match(data["episode_id"]):
                _tambah_peringatan(
                    data["peringatan"],
                    "pola_episode_id",
                    "info",
                    (
                        f"episode_id {data['episode_id']!r} tidak mengikuti pola "
                        "NP-YYYY-NNN seperti episode lain."
                    ),
                )

    catatan_global: list[dict] = []
    if len(distribusi_format) > 1:
        catatan_global.append(
            {
                "kode": "format_bervariasi",
                "tingkat": "info",
                "pesan": (
                    "Format bervariasi antar episode: "
                    + _format_distribusi(dict(distribusi_format))
                ),
            }
        )
    if data_episode and jumlah_cocok_pola == 0:
        catatan_global.append(
            {
                "kode": "pola_episode_id",
                "tingkat": "info",
                "pesan": (
                    "Tidak ada episode_id yang mengikuti pola NP-YYYY-NNN."
                ),
            }
        )

    statistik_kata = _statistik(
        [data["metrik"]["jumlah_kata"] for data in data_episode]
    )
    statistik_kalimat = _statistik(
        [data["metrik"]["jumlah_kalimat"] for data in data_episode]
    )
    median_kata = statistik_kata["median"]
    for data in data_episode:
        jumlah_kata = data["metrik"]["jumlah_kata"]
        selisih = (
            (jumlah_kata - median_kata) / median_kata * 100 if median_kata else 0.0
        )
        data["metrik"]["selisih_dari_median_kata_persen"] = round(selisih, 1)
        data["status_naskah"] = _status_naskah(data["peringatan"])

    ringkasan = {
        "jumlah_episode": len(data_episode),
        "jumlah_siap": sum(
            1 for data in data_episode if data["status_naskah"] == "siap"
        ),
        "jumlah_perlu_revisi": sum(
            1
            for data in data_episode
            if data["status_naskah"] == "perlu_revisi"
        ),
        "jumlah_galat": sum(
            1
            for data in data_episode
            for peringatan in data["peringatan"]
            if peringatan["tingkat"] == "galat"
        )
        + len(galat_list),
        "jumlah_peringatan": sum(
            1
            for data in data_episode
            for peringatan in data["peringatan"]
            if peringatan["tingkat"] == "peringatan"
        ),
        "distribusi_format": dict(sorted(distribusi_format.items())),
        "distribusi_rubrik": dict(sorted(distribusi_rubrik.items())),
        "distribusi_mode_subtitle": dict(sorted(distribusi_mode.items())),
        "episode_id_ganda": episode_id_ganda,
        "judul_ganda": judul_ganda,
        "konten_identik": konten_identik,
        "jumlah_kalimat_berulang": len(kalimat_berulang),
        "statistik_kata": statistik_kata,
        "statistik_kalimat": statistik_kalimat,
        "pola_episode_id": {
            "pola": POLA_EPISODE_ID.pattern,
            "cocok": jumlah_cocok_pola,
            "tidak_cocok": len(data_episode) - jumlah_cocok_pola,
        },
        "catatan": catatan_global,
    }

    return HasilAudit(
        folder_sumber=(
            Path(folder_sumber) if folder_sumber is not None else Path(".")
        ),
        episode=data_episode,
        pasangan=pasangan,
        kalimat_berulang=kalimat_berulang,
        galat=galat_list,
        ringkasan=ringkasan,
        lokasi_episode=lokasi_episode,
    )


def audit_folder(folder_episodes: str | Path) -> HasilAudit:
    """Muat lalu audit semua episode di bawah ``folder_episodes``."""
    daftar, galat = muat_banyak_episode(folder_episodes)
    return audit_banyak_episode(
        daftar, galat=galat, folder_sumber=Path(folder_episodes)
    )


def _episode_lain_dalam_grup(grup: Sequence[dict], label: str) -> list[str]:
    hasil: list[str] = []
    for item in grup:
        if label in item["episode"]:
            hasil.extend(x for x in item["episode"] if x != label)
    return sorted(set(hasil))


def _kemiripan_tertinggi(
    pasangan: Sequence[dict], label: str
) -> dict | None:
    kandidat = [
        item for item in pasangan if label in (item["a"], item["b"])
    ]
    if not kandidat:
        return None

    def lawan(item: dict) -> str:
        return item["b"] if item["a"] == label else item["a"]

    terbaik = min(
        kandidat,
        key=lambda item: (-item["kemiripan_leksikal"], lawan(item)),
    )
    return {
        "episode_lain": lawan(terbaik),
        "kemiripan_leksikal": terbaik["kemiripan_leksikal"],
        "kata_bersama": terbaik["kata_bersama"],
        "kalimat_sama": terbaik["kalimat_sama"],
    }


def laporan_episode(hasil: HasilAudit, label: str) -> dict:
    """Susun isi ``laporan_audit.json`` untuk satu episode."""
    data = next(
        (item for item in hasil.episode if item["folder"] == label), None
    )
    if data is None:
        raise AuditError(f"Episode tidak ditemukan dalam hasil audit: {label!r}")

    pasangan_terkait = [
        item for item in hasil.pasangan if label in (item["a"], item["b"])
    ]
    kalimat_terkait = [
        item for item in hasil.kalimat_berulang if label in item["episode"]
    ]
    posisi_episode = {
        "episode_id_ganda_dengan": _episode_lain_dalam_grup(
            hasil.ringkasan["episode_id_ganda"], label
        ),
        "judul_ganda_dengan": _episode_lain_dalam_grup(
            hasil.ringkasan["judul_ganda"], label
        ),
        "konten_identik_dengan": _episode_lain_dalam_grup(
            hasil.ringkasan["konten_identik"], label
        ),
        "kemiripan_tertinggi": _kemiripan_tertinggi(pasangan_terkait, label),
        "jumlah_kalimat_berulang": len(kalimat_terkait),
    }
    return {
        "versi_skema": VERSI_SKEMA,
        "sumber": SUMBER,
        "episode": data,
        "lintas_episode": {
            "posisi_episode": posisi_episode,
            "ringkasan": hasil.ringkasan,
            "pasangan_terkait": pasangan_terkait,
            "kalimat_berulang_terkait": kalimat_terkait,
            "galat_naskah": hasil.galat,
        },
    }


def ke_dict(hasil: HasilAudit) -> dict:
    """Serialisasi hasil audit lengkap (untuk ``--json`` dan ekspor)."""
    return {
        "versi_skema": VERSI_SKEMA,
        "sumber": SUMBER,
        "ringkasan": hasil.ringkasan,
        "episode": hasil.episode,
        "pasangan": hasil.pasangan,
        "kalimat_berulang": hasil.kalimat_berulang,
        "galat": hasil.galat,
    }


def tulis_laporan_per_episode(
    hasil: HasilAudit, hanya: Sequence[str] | None = None
) -> list[Path]:
    """Tulis ``laporan_audit.json`` di folder masing-masing episode.

    Setiap episode selalu ditulis ke folder episode itu sendiri sehingga tidak
    menimpa laporan episode lain. Penulisan memakai berkas sementara di folder
    tujuan lalu ``os.replace`` agar atomik.
    """
    label_urut = [data["folder"] for data in hasil.episode]
    if hanya is not None:
        diminta = list(dict.fromkeys(hanya))
        tidak_dikenal = [
            label for label in diminta if label not in hasil.lokasi_episode
        ]
        if tidak_dikenal:
            raise AuditError(
                "Episode tidak dikenal: " + ", ".join(tidak_dikenal)
            )
        label_urut = [label for label in label_urut if label in set(diminta)]

    target: list[tuple[str, Path]] = []
    for label in label_urut:
        folder = hasil.lokasi_episode.get(label)
        if folder is None:
            raise AuditError(f"Lokasi folder episode tidak diketahui: {label!r}")
        target.append((label, folder / NAMA_LAPORAN))

    resolved = [path.resolve() for _, path in target]
    if len(set(resolved)) != len(resolved):
        raise AuditError(
            "Dua episode menunjuk berkas laporan yang sama; penulisan dibatalkan."
        )

    ditulis: list[Path] = []
    for label, path in target:
        isi = laporan_episode(hasil, label)
        teks = json.dumps(isi, ensure_ascii=False, indent=2) + "\n"
        fd, nama_sementara = tempfile.mkstemp(
            prefix=".laporan_audit_", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as berkas:
                berkas.write(teks)
            os.replace(nama_sementara, path)
        except BaseException:
            try:
                os.unlink(nama_sementara)
            except OSError:
                pass
            raise
        ditulis.append(path)
    return ditulis


def format_laporan_teks(hasil: HasilAudit) -> str:
    """Ringkasan audit yang mudah dibaca di terminal."""
    ringkasan = hasil.ringkasan
    statistik_kata = ringkasan["statistik_kata"]
    baris = [
        "Audit Konsistensi Naskah Niskala Putra",
        f"Sumber        : {hasil.folder_sumber}",
        (
            f"Episode       : {ringkasan['jumlah_episode']} "
            f"(siap {ringkasan['jumlah_siap']}, "
            f"perlu revisi {ringkasan['jumlah_perlu_revisi']})"
        ),
        f"Format        : {_format_distribusi(ringkasan['distribusi_format'])}",
        f"Rubrik        : {_format_distribusi(ringkasan['distribusi_rubrik'])}",
        (
            "Mode subtitle : "
            f"{_format_distribusi(ringkasan['distribusi_mode_subtitle'])}"
        ),
        (
            "Kata          : "
            f"min {statistik_kata['min']}, "
            f"median {statistik_kata['median']}, "
            f"maks {statistik_kata['maks']}, "
            f"rata-rata {statistik_kata['rata_rata']}"
        ),
        (
            "Kalimat berulang lintas episode: "
            f"{ringkasan['jumlah_kalimat_berulang']}"
        ),
    ]

    for indeks, data in enumerate(hasil.episode, start=1):
        metrik = data["metrik"]
        baris.append("")
        baris.append(
            f"{indeks}. {data['folder']} "
            f"[{data['episode_id'] or '-'}] {data['judul'] or '-'}"
        )
        baris.append(
            "   Status : "
            f"{data['status_naskah']} | "
            f"{metrik['jumlah_kata']} kata | "
            f"{metrik['jumlah_paragraf']} paragraf | "
            f"{metrik['jumlah_kalimat']} kalimat | "
            f"rata {metrik['rata_kata_per_kalimat']} kata/kalimat | "
            f"estimasi baca {metrik['estimasi_baca_detik']} dtk"
        )
        if data["temuan_perlu_cek"]:
            baris.append(
                f"   [perlu cek] : {len(data['temuan_perlu_cek'])} temuan"
            )
        for peringatan in data["peringatan"]:
            baris.append(
                f"   - [{peringatan['tingkat']}] {peringatan['pesan']}"
            )

    if hasil.pasangan:
        baris.append("")
        baris.append("Kemiripan leksikal antar episode")
        for pasangan in hasil.pasangan:
            baris.append(
                f"  - {pasangan['a']} ~ {pasangan['b']}: "
                f"{pasangan['kemiripan_leksikal']:.3f} "
                f"({pasangan['kalimat_sama']} kalimat sama)"
            )

    if hasil.kalimat_berulang:
        baris.append("")
        baris.append("Kalimat berulang lintas episode")
        for item in hasil.kalimat_berulang[:10]:
            baris.append(
                f"  - [{', '.join(item['episode'])}] {item['kalimat']}"
            )
        if len(hasil.kalimat_berulang) > 10:
            baris.append(
                f"  ... dan {len(hasil.kalimat_berulang) - 10} kalimat lain."
            )

    if ringkasan["catatan"]:
        baris.append("")
        baris.append("Catatan lintas episode")
        for catatan in ringkasan["catatan"]:
            baris.append(
                f"  - [{catatan['tingkat']}] {catatan['pesan']}"
            )

    if hasil.galat:
        baris.append("")
        baris.append("Galat memuat naskah")
        for galat in hasil.galat:
            baris.append(f"  - {galat['folder']}: {galat['pesan']}")

    return "\n".join(baris)


def _buat_parser_argumen() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Audit konsistensi naskah Niskala Putra lintas episode dan tulis "
            "laporan_audit.json per episode."
        )
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=Path("episodes"),
        type=Path,
        help="Folder induk episodes/ atau satu folder episode (default: episodes).",
    )
    parser.add_argument(
        "--json",
        dest="sebagai_json",
        action="store_true",
        help="Cetak hasil audit lengkap sebagai JSON ke stdout.",
    )
    parser.add_argument(
        "--tanpa-tulis",
        action="store_true",
        help="Jangan menulis laporan_audit.json ke folder episode.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    argumen = _buat_parser_argumen().parse_args(argv)
    try:
        hasil = audit_folder(argumen.folder)
    except (AuditError, OSError) as exc:
        print(f"GALAT: {exc}", file=sys.stderr)
        return 1

    if not hasil.episode:
        print(
            f"GALAT: Tidak ada naskah {NAMA_NASKAH} yang bisa diaudit di "
            f"{argumen.folder}.",
            file=sys.stderr,
        )
        for galat in hasil.galat:
            print(f"  - {galat['folder']}: {galat['pesan']}", file=sys.stderr)
        return 1

    ditulis: list[Path] = []
    if not argumen.tanpa_tulis:
        try:
            ditulis = tulis_laporan_per_episode(hasil)
        except (AuditError, OSError) as exc:
            print(f"GALAT: Gagal menulis laporan audit: {exc}", file=sys.stderr)
            return 1

    if argumen.sebagai_json:
        print(json.dumps(ke_dict(hasil), ensure_ascii=False, indent=2))
    else:
        print(format_laporan_teks(hasil))
        if ditulis:
            print("")
            print("Laporan audit ditulis:")
            for path in ditulis:
                print(f"  - {path}")

    return 1 if hasil.galat else 0


if __name__ == "__main__":
    raise SystemExit(main())
