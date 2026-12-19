"""Parser naskah episode Niskala Putra (Tahap 1).

Tanggung jawab modul ini sengaja dibuat sempit:
- membaca frontmatter metadata tipis dari 01_naskah.md;
- memeriksa keberadaan empat berkas inti episode;
- mendeteksi penanda [perlu cek];
- mengekspor teks bacaan/subtitle yang bersih dari tag jeda internal.

Tidak ada dependensi eksternal, FFmpeg, render video, atau UI di sini.

Contoh pemakaian:
    python src/parser_naskah.py episodes/2026-12-20_batas-akal
    python src/parser_naskah.py episodes/2026-12-20_batas-akal --ekspor bacaan
    python src/parser_naskah.py episodes/2026-12-20_batas-akal --ekspor subtitle
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

__all__ = [
    "BERKAS_INTI",
    "FIELD_WAJIB",
    "Episode",
    "NaskahError",
    "Temuan",
    "baca_metadata",
    "bersihkan_tag_jeda",
    "cari_perlu_cek",
    "ekspor_teks",
    "format_laporan",
    "main",
    "muat_episode",
    "periksa_berkas_inti",
    "pisahkan_frontmatter",
    "validasi_metadata",
]

BERKAS_INTI: tuple[str, ...] = (
    "01_naskah.md",
    "02_vo.mp3",
    "03_sub.srt",
    "04_master.mp4",
)

FIELD_WAJIB: tuple[str, ...] = (
    "episode_id",
    "judul",
    "format",
    "rubrik",
    "mode_subtitle",
)

FORMAT_VALID: tuple[str, ...] = ("9:16", "16:9")
MODE_SUBTITLE_VALID: tuple[str, ...] = ("bersih", "burn_in")

ModeEkspor = Literal["bacaan", "subtitle"]

# Tag jeda internal, misalnya [jeda 1d], [jeda 0.5d], [jeda 2 dtk], atau [JEDA].
POLA_JEDA = re.compile(r"\[\s*jeda\b[^\]\r\n]*\]", re.IGNORECASE)

# Penanda editorial yang wajib memicu peringatan sebelum rilis.
POLA_PERLU_CEK = re.compile(r"\[\s*perlu\s+cek\s*\]", re.IGNORECASE)

POLA_KUNCI = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$")
POLA_HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s+|$)")
POLA_GARIS = re.compile(r"^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")

# Pemecah kalimat sederhana untuk ekspor subtitle (bukan pengganti timing SRT).
POLA_BATAS_KALIMAT = re.compile(r"(?<=[.!?…])\s+|(?<=[.!?…][\"'”’])\s+")


class NaskahError(ValueError):
    """Kesalahan struktur atau pembacaan naskah episode."""


@dataclass(frozen=True)
class Temuan:
    """Satu kemunculan penanda [perlu cek] di dalam naskah."""

    baris: int
    potongan: str


@dataclass
class Episode:
    """Hasil pembacaan satu episode."""

    folder: Path
    naskah: Path
    metadata: dict[str, str]
    isi: str
    baris_awal_isi: int
    berkas_inti: dict[str, bool] = field(default_factory=dict)
    temuan_perlu_cek: list[Temuan] = field(default_factory=list)
    masalah_metadata: list[str] = field(default_factory=list)

    @property
    def berkas_lengkap(self) -> bool:
        return all(self.berkas_inti.values())

    @property
    def siap(self) -> bool:
        return (
            self.berkas_lengkap
            and not self.temuan_perlu_cek
            and not self.masalah_metadata
        )


def _normalisasi_newline(teks: str) -> str:
    return teks.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def pisahkan_frontmatter(teks_naskah: str) -> tuple[dict[str, str], str, int]:
    """Pisahkan frontmatter tipis dari isi naskah.

    Mengembalikan (metadata, isi_setelah_frontmatter, nomor_baris_awal_isi).
    Frontmatter hanya mendukung pasangan ``kunci: nilai`` datar tanpa YAML
    bersarang. Nilai boleh dikutip dan boleh diikuti komentar ``#``.
    """
    teks = _normalisasi_newline(teks_naskah)
    baris = teks.split("\n")

    if not baris or baris[0].strip() != "---":
        raise NaskahError("Naskah harus diawali baris '---' untuk frontmatter.")

    penutup = next(
        (indeks for indeks in range(1, len(baris)) if baris[indeks].strip() == "---"),
        None,
    )
    if penutup is None:
        raise NaskahError("Frontmatter tidak ditutup dengan baris '---'.")

    metadata: dict[str, str] = {}
    for indeks in range(1, penutup):
        mentah = baris[indeks].strip()
        if not mentah or mentah.startswith("#"):
            continue

        cocok = POLA_KUNCI.match(mentah)
        if not cocok:
            raise NaskahError(
                f"Baris frontmatter {indeks + 1} tidak dikenali: {mentah!r}."
            )

        kunci, nilai_mentah = cocok.group(1), cocok.group(2)
        if kunci in metadata:
            raise NaskahError(
                f"Kunci frontmatter ganda di baris {indeks + 1}: {kunci!r}."
            )
        metadata[kunci] = _urai_nilai(nilai_mentah, indeks + 1)

    isi = "\n".join(baris[penutup + 1 :])
    baris_awal_isi = penutup + 2  # nomor baris berbasis 1 untuk baris setelah penutup
    return metadata, isi, baris_awal_isi


def _urai_nilai(mentah: str, nomor_baris: int) -> str:
    mentah = mentah.strip()
    if not mentah:
        return ""

    if mentah[0] in "\"'":
        kutip = mentah[0]
        hasil: list[str] = []
        indeks = 1
        tutup: int | None = None

        while indeks < len(mentah):
            huruf = mentah[indeks]
            if (
                huruf == "\\"
                and indeks + 1 < len(mentah)
                and mentah[indeks + 1] in (kutip, "\\")
            ):
                hasil.append(mentah[indeks + 1])
                indeks += 2
                continue
            if huruf == kutip:
                tutup = indeks
                break
            hasil.append(huruf)
            indeks += 1

        if tutup is None:
            raise NaskahError(
                f"Nilai berkuota di baris {nomor_baris} tidak memiliki tanda kutip penutup."
            )

        sisa = mentah[tutup + 1 :].strip()
        if sisa and not sisa.startswith("#"):
            raise NaskahError(
                f"Teks setelah tanda kutip di baris {nomor_baris} tidak dikenali: {sisa!r}."
            )
        return "".join(hasil)

    komentar = re.search(r"(?:^|\s)#", mentah)
    if komentar:
        mentah = mentah[: komentar.start()].rstrip()
    return mentah


def baca_metadata(teks_naskah: str) -> dict[str, str]:
    """Baca metadata tipis dari teks naskah lengkap."""
    metadata, _, _ = pisahkan_frontmatter(teks_naskah)
    return metadata


def validasi_metadata(metadata: Mapping[str, str]) -> list[str]:
    """Kembalikan daftar masalah metadata; daftar kosong berarti valid."""
    masalah: list[str] = []

    for field_wajib in FIELD_WAJIB:
        if field_wajib not in metadata:
            masalah.append(f"Field wajib '{field_wajib}' tidak ditemukan.")
            continue

        nilai = metadata[field_wajib].strip()
        if field_wajib == "rubrik":
            continue  # rubrik boleh dikosongkan
        if not nilai:
            masalah.append(f"Field '{field_wajib}' tidak boleh kosong.")
            continue

        if field_wajib == "format" and nilai not in FORMAT_VALID:
            masalah.append(
                f"format harus salah satu dari {', '.join(FORMAT_VALID)}; "
                f"ditemukan {nilai!r}."
            )
        elif field_wajib == "mode_subtitle" and nilai not in MODE_SUBTITLE_VALID:
            masalah.append(
                "mode_subtitle harus salah satu dari "
                f"{', '.join(MODE_SUBTITLE_VALID)}; ditemukan {nilai!r}."
            )

    return masalah


def periksa_berkas_inti(folder: str | Path) -> dict[str, bool]:
    """Periksa keberadaan empat berkas inti di folder episode."""
    folder = Path(folder)
    return {nama: (folder / nama).is_file() for nama in BERKAS_INTI}


def cari_perlu_cek(teks: str, baris_awal: int = 1) -> list[Temuan]:
    """Temukan semua penanda [perlu cek] beserta nomor baris dan kutipannya."""
    temuan: list[Temuan] = []
    for indeks, baris in enumerate(_normalisasi_newline(teks).split("\n")):
        for cocok in POLA_PERLU_CEK.finditer(baris):
            # Jendela kutipan diambil di sekitar penanda agar [perlu cek] selalu terlihat.
            awal = max(0, cocok.start() - 60)
            akhir = min(len(baris), cocok.end() + 60)
            potongan = baris[awal:akhir].strip()
            if awal > 0:
                potongan = "..." + potongan
            if akhir < len(baris):
                potongan = potongan + "..."
            temuan.append(Temuan(baris=baris_awal + indeks, potongan=potongan))
    return temuan


def bersihkan_tag_jeda(teks: str) -> str:
    """Hapus tag jeda internal dan rapikan spasi tanpa merusak baris baru."""
    teks = _normalisasi_newline(teks)
    hasil = [
        _rapikan_spasi(POLA_JEDA.sub(" ", baris))
        for baris in teks.split("\n")
    ]
    return "\n".join(hasil)


def _rapikan_spasi(teks: str) -> str:
    teks = re.sub(r"[ \t]+", " ", teks).strip()
    teks = re.sub(r" +([,.;:!?])", r"\1", teks)
    teks = re.sub(r"([(\[]) +", r"\1", teks)
    teks = re.sub(r" +([)\]}])", r"\1", teks)
    return teks


def _kumpulkan_paragraf(isi: str) -> list[str]:
    """Ubah isi Markdown menjadi paragraf polos yang sudah bersih."""
    paragraf: list[str] = []
    buffer: list[str] = []

    def selesaikan_paragraf() -> None:
        if not buffer:
            return
        teks = " ".join(buffer)
        buffer.clear()
        teks = POLA_JEDA.sub(" ", teks)
        teks = POLA_PERLU_CEK.sub(" ", teks)
        teks = _rapikan_spasi(teks)
        if teks:
            paragraf.append(teks)

    for baris in _normalisasi_newline(isi).split("\n"):
        polos = baris.strip()
        if not polos:
            selesaikan_paragraf()
            continue
        if POLA_HEADING.match(polos) or POLA_GARIS.match(polos):
            selesaikan_paragraf()
            continue
        buffer.append(polos)

    selesaikan_paragraf()
    return paragraf


def ekspor_teks(episode: Episode, mode: ModeEkspor = "bacaan") -> str:
    """Ekspor teks bersih episode untuk pembacaan atau bahan subtitle.

    - ``bacaan``: paragraf utuh dipisah baris kosong.
    - ``subtitle``: satu kalimat per baris, tanpa nomor dan tanpa timing.

    Frontmatter, baris heading Markdown, tag jeda internal, dan penanda
    [perlu cek] tidak ikut diekspor.
    """
    paragraf = _kumpulkan_paragraf(episode.isi)

    if mode == "bacaan":
        keluaran = "\n\n".join(paragraf)
    elif mode == "subtitle":
        kalimat: list[str] = []
        for satu_paragraf in paragraf:
            kalimat.extend(
                potongan.strip()
                for potongan in POLA_BATAS_KALIMAT.split(satu_paragraf)
                if potongan.strip()
            )
        keluaran = "\n".join(kalimat)
    else:
        raise ValueError(f"Mode ekspor tidak dikenal: {mode!r}")

    return keluaran + ("\n" if keluaran else "")


def muat_episode(lokasi: str | Path) -> Episode:
    """Muat episode dari folder episode atau langsung dari berkas naskahnya."""
    path = Path(lokasi)

    if path.is_dir():
        folder = path
        naskah_path = folder / "01_naskah.md"
    elif path.is_file():
        folder = path.parent
        naskah_path = path
    else:
        raise NaskahError(f"Folder atau berkas episode tidak ditemukan: {path}")

    if not naskah_path.is_file():
        raise NaskahError(f"Naskah tidak ditemukan: {naskah_path}")

    try:
        teks = naskah_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise NaskahError(f"Gagal membaca naskah {naskah_path}: {exc}") from exc

    metadata, isi, baris_awal_isi = pisahkan_frontmatter(teks)

    return Episode(
        folder=folder,
        naskah=naskah_path,
        metadata=metadata,
        isi=isi,
        baris_awal_isi=baris_awal_isi,
        berkas_inti=periksa_berkas_inti(folder),
        temuan_perlu_cek=cari_perlu_cek(isi, baris_awal_isi),
        masalah_metadata=validasi_metadata(metadata),
    )


def format_laporan(episode: Episode) -> str:
    """Susun laporan ringkas untuk ditampilkan di CLI."""
    baris: list[str] = [
        f"Episode : {episode.folder.name or episode.folder}",
        f"Folder  : {episode.folder}",
        f"Naskah  : {episode.naskah.name}",
        "",
        "Metadata",
    ]

    for kunci in FIELD_WAJIB:
        if kunci not in episode.metadata:
            baris.append(f"  {kunci:<14}: (tidak ada)")
            continue
        nilai = episode.metadata[kunci]
        baris.append(f"  {kunci:<14}: {nilai if nilai else '(kosong)'}")

    if episode.masalah_metadata:
        baris.append("")
        baris.append("Masalah metadata")
        for masalah in episode.masalah_metadata:
            baris.append(f"  - {masalah}")

    baris.append("")
    baris.append("Berkas inti")
    for nama, ada in episode.berkas_inti.items():
        status = "ADA" if ada else "BELUM ADA"
        baris.append(f"  {nama:<15} {status}")

    baris.append("")
    baris.append(f"Peringatan [perlu cek]: {len(episode.temuan_perlu_cek)} temuan")
    for temuan in episode.temuan_perlu_cek:
        baris.append(f"  - baris {temuan.baris}: {temuan.potongan}")

    alasan_belum_siap: list[str] = []
    if not episode.berkas_lengkap:
        jumlah_belum_ada = sum(1 for ada in episode.berkas_inti.values() if not ada)
        alasan_belum_siap.append(f"{jumlah_belum_ada} berkas inti belum ada")
    if episode.temuan_perlu_cek:
        alasan_belum_siap.append(
            f"{len(episode.temuan_perlu_cek)} penanda [perlu cek]"
        )
    if episode.masalah_metadata:
        alasan_belum_siap.append(
            f"{len(episode.masalah_metadata)} masalah metadata"
        )

    baris.append("")
    if alasan_belum_siap:
        baris.append(
            "Status kesiapan: BELUM SIAP (" + "; ".join(alasan_belum_siap) + ")"
        )
    else:
        baris.append("Status kesiapan: SIAP")

    return "\n".join(baris)


def _buat_parser_argumen() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Periksa metadata, empat berkas inti, penanda [perlu cek], dan "
            "ekspor teks bersih episode Niskala Putra."
        )
    )
    parser.add_argument(
        "episode",
        type=Path,
        help="Folder episode atau berkas 01_naskah.md.",
    )
    parser.add_argument(
        "--ekspor",
        choices=("bacaan", "subtitle"),
        metavar="{bacaan,subtitle}",
        help=(
            "Cetak teks bersih ke stdout: 'bacaan' (paragraf utuh) atau "
            "'subtitle' (satu kalimat per baris)."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = _buat_parser_argumen()
    argumen = parser.parse_args(argv)

    try:
        episode = muat_episode(argumen.episode)
    except (NaskahError, OSError) as exc:
        print(f"GALAT: {exc}", file=sys.stderr)
        return 1

    if argumen.ekspor is not None:
        sys.stdout.write(ekspor_teks(episode, argumen.ekspor))
    else:
        print(format_laporan(episode))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
