"""Skema data mesin otak Niskala Putra (single-track Layar = VO).

Skema mengikuti kontrak produksi 9:16 yang sudah ada. Deskripsi field
diadaptasi dari aturan MRD_NISKALA_PUTRA_v0.2 Bagian 2 & 3: gaya tenang,
membumi, konkret, tanpa mengarang fakta/dalil/tokoh/pengalaman, dan anti-AI
slop. Tidak ada berkas aturan eksternal yang diwajibkan.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

__all__ = [
    "KATA_SAMBUNG_INGGRIS",
    "AdeganVideo",
    "DrafProduksiVideo",
    "HasilAudit",
    "IntiCatatan",
    "rapikan_kunci_broll",
]

KATA_SAMBUNG_INGGRIS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "and", "or",
    "by", "from", "into", "over", "under", "near", "some", "this", "that",
}


def rapikan_kunci_broll(nilai: list[str]) -> list[str]:
    """Batasi kunci B-roll menjadi maksimal 3 frasa pendek (masing-masing maksimal 3 kata).

    Kunci stok video yang baik adalah objek atau suasana umum (``typing laptop``,
    ``computer screen``), bukan frasa puitis panjang. Fungsi ini juga membuang
    kata sambung Inggris yang tidak membantu pencarian.
    """
    hasil: list[str] = []
    for item in nilai or []:
        bersih = " ".join(str(item).lower().split()).strip(" .,;:!?\"'")
        if not bersih:
            continue
        kata = [k for k in bersih.split() if k not in KATA_SAMBUNG_INGGRIS]
        if not kata:
            continue
        # Frasa panjang dirapikan ke 3 kata terakhir (inti benda biasanya di ujung frasa Inggris).
        pendek = " ".join(kata[-3:] if len(kata) > 3 else kata)
        if pendek and pendek not in hasil:
            hasil.append(pendek)
        if len(hasil) >= 3:
            break
    return hasil


class IntiCatatan(BaseModel):
    """Hasil ekstraksi murni dari catatan/draf mentah tanpa tambahan fakta atau motivasi kosong."""

    judul_inti: str = Field(
        description="Judul kerja singkat, lugas, dan faktual terdiri dari 3 sampai 5 kata."
    )
    tesis: str = Field(
        description=(
            "Satu kalimat klaim utama yang paling tajam dari bahan mentah, sedekat mungkin "
            "dengan diksi aslinya. Bukan ringkasan sopan, bukan daftar, tidak boleh "
            "dilembutkan, dan tidak boleh menambah fakta/dalil/tokoh di luar bahan mentah."
        )
    )
    pemicu: str = Field(
        description=(
            "Fakta lapangan, kejadian nyata, atau observasi konkret yang benar-benar ada "
            "di bahan mentah; dilarang mengarang peristiwa atau pengalaman pribadi."
        )
    )
    gesekan: list[str] = Field(
        description=(
            "Daftar 1 sampai 3 masalah atau hambatan spesifik yang muncul dari fakta bahan "
            "mentah; dilarang mengarang masalah di luar bahan mentah."
        )
    )
    titik_jernih: str = Field(
        description=(
            "Solusi praktis, batas kerja, atau cara pandang tenang yang menyelesaikan "
            "gesekan; tetap bersumber dari bahan mentah dan tanpa nada menggurui."
        )
    )
    jangkar_benda: str = Field(
        description=(
            "Satu benda fisik konkret yang benar-benar disebut atau terlihat di bahan mentah "
            "AKTIF (contoh: map kuning, kopi dingin, lampu meja, nota belanja kusut). "
            "Bukan abstraksi seperti 'waktu', 'rasa', atau 'teknologi'. "
            "Dilarang memakai benda dari episode sebelumnya jika tidak ada di bahan mentah ini."
        )
    )
    kunci_broll: list[str] = Field(
        default_factory=list,
        description=(
            "1 sampai 3 kata kunci stok video yang umum dan langsung bisa dicari "
            "(contoh: 'typing laptop', 'computer screen', 'notes desk', 'server rack'). "
            "Bukan frasa majemuk puitis dan bukan kalimat."
        ),
    )

    @field_validator("kunci_broll")
    @classmethod
    def _validasi_kunci_broll(cls, nilai: list[str]) -> list[str]:
        return rapikan_kunci_broll(nilai)


class AdeganVideo(BaseModel):
    """Satu segmen tunggal (teks layar = suara narator) untuk video vertikal 9:16."""

    nomor: int = Field(description="Nomor urut adegan dimulai dari 1.")
    teks: str = Field(
        description=(
            "Satu kalimat utuh (idealnya 12 sampai 18 kata) dengan tanda baca alami, "
            "ritme tenang, lugas, dan membumi. Kalimat ini sekaligus tampil di layar DAN "
            "dibacakan persis oleh narator (single-track). Tidak berakhir dengan kata depan/"
            "kata sambung dan tidak memuat tag internal seperti [jeda]/[napas]/[vo_note]."
        )
    )
    prompt_visual: str = Field(
        description=(
            "Deskripsi metafora benda fisik konkret dalam bahasa Inggris (10-18 kata) "
            "untuk gaya paper-cut, tanpa tulisan/huruf/angka."
        )
    )
    kunci_broll: list[str] = Field(
        default_factory=list,
        description=(
            "1 sampai 3 kata kunci stok video umum untuk adegan ini "
            "(contoh: 'empty office desk', 'night bus window', 'typing laptop'). "
            "Huruf kecil, maksimal 3 kata per kunci, bukan frasa puitis."
        ),
    )

    @field_validator("kunci_broll")
    @classmethod
    def _validasi_kunci_broll(cls, nilai: list[str]) -> list[str]:
        return rapikan_kunci_broll(nilai)


class DrafProduksiVideo(BaseModel):
    """Paket lengkap draf konten video jalur tunggal hasil olahan Agen Penulis."""

    judul_kerja: str = Field(description="Judul kerja singkat 3 sampai 5 kata.")
    scene_video: list[AdeganVideo] = Field(
        description="Daftar adegan video vertikal berurutan (idealnya 4 sampai 6 adegan)."
    )


class HasilAudit(BaseModel):
    """Hasil pemeriksaan Agen Kritikus terhadap aturan MRD & Style Bible."""

    lolos_audit: bool = Field(
        description=(
            "True jika seluruh naskah bebas dari AI slop, kalimat >28 kata, dan patuh "
            "pada aturan MRD; False jika perlu revisi."
        )
    )
    daftar_temuan: list[str] = Field(
        description=(
            "Daftar spesifik pelanggaran aturan MRD, klise AI, kalimat terlalu panjang, "
            "kalimat terpotong, atau pelanggaran nada. Kosongkan jika lolos."
        )
    )
    instruksi_revisi: str = Field(
        description=(
            "Arahan perbaikan singkat dan konkret bagi Agen Penulis jika lolos_audit "
            "bernilai False. Pada mode Parafrase Terarah, perbaiki hanya bagian bermasalah "
            "tanpa menambah makna baru."
        )
    )
