"""UI ringkas uji naskah & saringan gaya anti-AI Niskala Putra (Streamlit).

Menjalankan:
    uv run streamlit run src/app_ui.py
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import streamlit as st

try:  # dipakai sebagai paket (src.app_ui) maupun skrip streamlit
    from .parser_naskah import (
        Episode,
        NaskahError,
        cari_perlu_cek,
        ekspor_teks,
        pisahkan_frontmatter,
        validasi_metadata,
    )
except ImportError:  # pragma: no cover - jalur `streamlit run src/app_ui.py`
    from parser_naskah import (
        Episode,
        NaskahError,
        cari_perlu_cek,
        ekspor_teks,
        pisahkan_frontmatter,
        validasi_metadata,
    )

__all__ = [
    "BATAS_KATA_BERULANG",
    "BATAS_KATA_KALIMAT",
    "KATA_UMUM",
    "BarisPerluCek",
    "HasilUji",
    "KalimatPanjang",
    "analisis_anti_ai",
    "audit_anti_ai",
    "bersihkan_naskah",
    "main",
    "uji_naskah",
]

# Ambang gaya penulisan (mudah disetel tanpa menyentuh parser).
BATAS_KATA_KALIMAT = 28
BATAS_KATA_BERULANG = 5
PANJANG_MIN_KATA_ULANG = 4

# Kata fungsi/filler bahasa Indonesia yang tidak dihitung sebagai pengulangan.
KATA_UMUM = frozenset(
    """
    ada adalah agar akan aku amat anda apa apabila apakah atas atau bagaimana
    bagai bagi bahwa bahkan banyak beberapa begitu belum benar berapa bila
    bisa boleh bukan cara cukup dalam dan dapat dari daripada demikian dengan
    di dia harus hal hanya ini itu ia jadi jika juga kalau kami kamu kan
    karena kata ke kepada ketika kita lagi lain lalu lebih maka masih maupun
    melainkan mereka mengapa menjadi menurut meski namun oleh pada para pasti
    per perlu pula pun saat saja sama sambil sampai sangat saya sebagai sebab
    sebelum sedang sehingga sejak sekali selama seluruh semua sendiri seperti
    serta setelah setiap supaya tanpa tapi telah tentang tersebut tetapi tidak
    untuk yaitu yakni yang sudah sering kembali
    """.split()
)

POLA_KATA = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
POLA_TAG_INTERNAL = re.compile(
    r"\[\s*(?:jeda|napas|vo[_\s-]?note|perlu\s+cek)\b[^\]\r\n]*\]",
    re.IGNORECASE,
)
POLA_TAG_NAPAS_VO_NOTE = re.compile(
    r"\[\s*(?:napas|vo[_\s-]?note)\b[^\]\r\n]*\]",
    re.IGNORECASE,
)
POLA_BATAS_KALIMAT = re.compile(
    r"(?<=[.!?…])\s+|(?<=[.!?…][\"'”’])\s+"
)
POLA_HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s+|$)")
POLA_GARIS_MD = re.compile(r"^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")
POLA_ESCAPE_MD = re.compile(r"([\\`*<>])")

KUNCI_INPUT = "naskah_mentah"
KUNCI_HASIL = "hasil_uji_naskah"
KUNCI_REVISI = "hasil_revisi_otak_nalar"

# ---------------------------------------------------------------------------
# Saringan gaya anti-AI langsung dari MRD v0.2 Bagian 2 (tanpa kartrid baru).
# ---------------------------------------------------------------------------

POLA_KLISE_AI = tuple(
    re.compile(pola, re.IGNORECASE)
    for pola in (
        r"\bdi\s+era\s+(?:yang\s+)?serba\s+cepat(?:\s+ini)?\b",
        r"\bdi\s+era\s+(?:digital|modern|teknologi)(?:\s+ini)?\b",
        r"\bpernahkah\s+(?:kamu|anda|kita)\s+bertanya[- ]tanya\b",
        r"\bpernahkah\s+(?:kamu|anda|kita)\s+merasakan\b",
        r"\bdi\s+balik\s+hiruk[- ]pikuk\b",
        r"\bmari\s+kita\s+selami(?:\s+lebih\s+dalam)?\b",
        r"\bmari\s+kita\s+(?:bahas|simak|telusuri|kupas|renungkan)\b",
        r"\bdi\s+zaman\s+(?:yang\s+)?(?:serba\s+)?(?:modern|cepat|digital|canggih)(?:\s+ini)?\b",
        r"\bpada\s+zaman\s+(?:sekarang|modern|digital)(?:\s+ini)?\b",
        r"\bseiring\s+(?:dengan\s+)?(?:perkembangan|kemajuan)\s+(?:zaman|teknologi|era)\b",
        r"\b(?:tidak|tak)\s+dapat\s+dipungkiri\b",
        r"\bsudah\s+tidak\s+asing\s+lagi\b",
        r"\bsiapa\s+yang\s+tidak\s+kenal\b",
        r"\bdi\s+tengah\s+(?:derasnya|hiruk[- ]pikuk|arus|kesibukan)\b",
        r"\bdalam\s+kehidupan\s+sehari[- ]hari\b",
        r"\bperlu\s+diketahui\s+bahwa\b",
        r"\bbayangkan\s+(?:sejenak|jika|bila)\b",
        r"\bmenjadi\s+topik\s+yang\s+hangat\b",
        r"\bakhir[- ]akhir\s+ini\s+ramai\s+dibicarakan\b",
    )
)

POLA_KONTRAS_BINER = (
    re.compile(
        r"\bbukan\s+(?:(?:soal|hanya|sekadar|sekedar)\s+)?[^.!?]{0,120}?"
        r"(?:,\s*|\s+)(?:melainkan|tetapi|tapi|namun)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:tidak|tak)\s+(?:hanya|sekadar|sekedar)\b[^.!?]{0,120}?"
        r"\b(?:melainkan|tetapi|tapi|namun)\b",
        re.IGNORECASE,
    ),
)

KATA_SIFAT_DEKORATIF = frozenset(
    """
    tenang jernih indah elok anggun elegan mewah megah agung mulia suci
    sakral magis ajaib menakjubkan memukau menawan memesona menyejukkan
    menenangkan menghangatkan menginspirasi inspiratif memberdayakan bermakna
    mendalam sempurna harmonis seimbang lembut halus hangat cerah bersinar
    berkilau gemilang kaya berwarna hidup dinamis kreatif inovatif produktif
    positif optimis motivatif transformatif autentik tulus murni luhur bijak
    arif sederhana damai tenteram tentram nyaman aman kuat tangguh hebat
    dahsyat abadi langgeng kekal sejati utuh lengkap paripurna berkesan
    mengesankan menyenangkan membahagiakan menumbuhkan menguatkan menyegarkan
    menyentuh menggugah estetik estetis puitis romantis dramatis sinematik
    ikonik legendaris monumental spektakuler fantastis mengagumkan berwibawa
    berkelas bermartabat berintegritas visioner progresif revolusioner radikal
    fundamental esensial vital signifikan krusial strategis optimal maksimal
    efektif efisien kondusif suportif inklusif kolaboratif sinergis holistik
    komprehensif integral universal transendental spiritual religius kudus
    ilahiah rabbani insani humanis natural alami organik minimalis modern
    klasik tradisional kontemporer futuristik adaptif responsif proaktif prima
    unggul terbaik istimewa spesial eksklusif premium memikat
    """.split()
)

POLA_AWALAN_FILLER = re.compile(
    r"^(?:yang|dan|serta|merasa|terasa|terlihat|tampak|begitu|sangat|lebih|"
    r"amat|sungguh|benar-benar|serasa|sebuah|suasana(?:nya)?|rasanya|menjadi|"
    r"adalah|itu|ini|kita|kami|aku|saya|mereka|dia|ia|hadir)\s+",
    re.IGNORECASE,
)
POLA_FRASA_SIFAT = re.compile(
    r"^(?:penuh|sarat|kaya|serba|bernuansa|menggugah|menyentuh|memberi(?:kan)?)\s+[a-z]+",
    re.IGNORECASE,
)
POLA_TRINITAS = re.compile(
    r"([^,.;:!?()]{1,50}(?:,\s*[^,.;:!?()]{1,50}){1,3},?\s+(?:dan|serta)\s+"
    r"[^,.;:!?()]{1,50})",
    re.IGNORECASE,
)

POLA_PENUTUP_BROSUR = tuple(
    re.compile(pola, re.IGNORECASE)
    for pola in (
        r"\bpada\s+akhirnya\b[^.!?]{0,80}?\bkembali\s+ke\s+diri\b",
        r"\bsemua(?:nya)?\s+(?:akan\s+)?kembali\s+ke\s+diri\s+(?:kita|sendiri|kita\s+sendiri)?\b",
        r"\bkembali\s+ke\s+diri\s+(?:sendiri|kita)\b",
        r"\bjadilah\s+(?:versi\s+terbaik|pribadi\s+yang|manusia\s+yang|diri\s+(?:sendiri|yang))\b",
        r"\bjadilah\s+[a-z]+\b",
        r"\bmulailah?\s+dari\s+(?:diri|hal\s+kecil|sekarang|langkah\s+kecil)\b",
        r"\bpercayalah\b",
        r"\byakinlah\b",
        r"\bingatlah\b",
        r"\bjangan\s+pernah\s+menyerah\b",
        r"\bteruslah\s+(?:melangkah|berjuang|berkembang|tumbuh|bersinar|berkarya|belajar)\b",
        r"\b(?:tak|tidak)\s+ada\s+(?:yang\s+)?(?:mustahil|tak\s+mungkin)\b",
        r"\bsemua(?:nya)?\s+(?:akan\s+)?(?:indah\s+)?pada\s+waktunya\b",
        r"\bsemuanya\s+akan\s+(?:baik-baik\s+saja|indah|terasa\s+indah)\b",
        r"\bkuncinya\s+adalah\b",
        r"\brahasianya\s+adalah\b",
        r"\bhidup\s+adalah\s+(?:pilihan|perjalanan|anugerah|hadiah)\b",
        r"\bberdamailah\s+dengan\s+diri\b",
        r"\bmari\s+kita\s+(?:berdamai|bersyukur|bangkit|berubah|bergerak|tumbuh|berbenah|menjadi|memulai|berbuat)\b",
        r"\btemukan\s+(?:kedamaian|kebahagiaan|makna|jati\s+diri|dirimu)\b",
        r"\b(?:bangkitlah|bersinarlah)\b|\bbangkit\s+dan\s+bersinar\b",
        r"\bkita\s+semua\s+(?:mampu|bisa|berhak)\b",
        r"\bubah\s+dunia\b|\bwujudkan\s+(?:impian|mimpi)\b|\bkejar\s+(?:mimpi|impian)\b",
        r"\bselalu\s+ada\s+harapan\b|\bharapan\s+selalu\s+ada\b",
        r"\bsemua\s+usaha(?:mu|kita)?\s+(?:tidak|tak)\s+sia-sia\b",
        r"\btetap\s+semangat\b",
        r"\bpada\s+akhirnya,?\s+(?:kita|kamu|anda)\s+(?:akan\s+)?(?:menemukan|kembali|sampai)\b",
        r"\bdirimu\s+adalah\s+(?:kunci|jawaban|awal)\b",
        r"\bsegala\s+sesuatu\s+(?:terjadi|ada)\s+(?:karena|untuk)\s+(?:alasan|kebaikan)\b",
        r"\bakhirnya\b[^.!?]{0,80}?\bkembali\s+(?:ke|pada)\s+diri\b",
        r"\bkembali\s+(?:ke|pada)\s+diri\s+(?:sendiri|kita)\b",
        r"\bkeseimbangan\s+dalam\s+keheningan\b",r"\bdi\s+tengah\s+kebisingan\b",r"^\s*akhirnya\b",
        r"\b(?:keputusan|semua(?:nya)?|kunci(?:nya)?)\s+(?:tetap|ada|kembali)\s+(?:di|pada|ke)\s+diri\b",
    )
)


def _normalisasi_newline(teks: str) -> str:
    return teks.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _paragraf_bersih(teks: str) -> list[str]:
    """Ambil paragraf teks polos untuk analisis kalimat (tanpa tag/heading)."""
    teks = _normalisasi_newline(teks or "")
    baris = teks.split("\n")
    if baris and baris[0].strip() == "---":
        penutup = next(
            (i for i in range(1, len(baris)) if baris[i].strip() == "---"),
            None,
        )
        baris = baris[penutup + 1 :] if penutup is not None else baris[1:]

    paragraf: list[str] = []
    buffer: list[str] = []

    def selesaikan() -> None:
        if not buffer:
            return
        gabung = POLA_TAG_INTERNAL.sub(" ", " ".join(buffer))
        gabung = re.sub(r"[*_`]+", "", gabung)
        gabung = re.sub(r"\s+", " ", gabung).strip()
        if gabung:
            paragraf.append(gabung)
        buffer.clear()

    for satu_baris in baris:
        polos = satu_baris.strip()
        if not polos:
            selesaikan()
            continue
        if POLA_HEADING.match(polos) or POLA_GARIS_MD.match(polos):
            selesaikan()
            continue
        buffer.append(polos)
    selesaikan()
    return paragraf


def _daftar_kalimat(teks: str) -> list[str]:
    kalimat: list[str] = []
    for satu_paragraf in _paragraf_bersih(teks):
        for potongan in POLA_BATAS_KALIMAT.split(satu_paragraf):
            potongan = potongan.strip()
            if potongan:
                kalimat.append(potongan)
    return kalimat


def _pecah_item_daftar(teks_daftar: str) -> list[str]:
    hasil: list[str] = []
    for potong in teks_daftar.split(","):
        for item in re.split(r"\s+(?:dan|serta)\s+", potong, flags=re.IGNORECASE):
            bersih = item.strip(" ,")
            if bersih:
                hasil.append(bersih)
    return hasil


def _frasa_sifat_dekoratif(frasa: str) -> bool:
    bersih = frasa.strip().strip("\"'“”‘’").lower()
    while True:
        baru = POLA_AWALAN_FILLER.sub("", bersih).strip()
        if baru == bersih:
            break
        bersih = baru
    if not bersih:
        return False
    if POLA_FRASA_SIFAT.match(bersih):
        return True
    kata = re.findall(r"[a-z]+", bersih)
    if not kata:
        return False
    return kata[-1] in KATA_SIFAT_DEKORATIF


def _ada_trinitas(kalimat: str) -> bool:
    for cocok in POLA_TRINITAS.finditer(kalimat):
        item = _pecah_item_daftar(cocok.group(1))
        if len(item) == 3 and sum(map(_frasa_sifat_dekoratif, item)) >= 2:
            return True
    polos = kalimat.strip(" .!?;:,…\"'“”‘’")
    bagian = [
        b.strip(" ,")
        for b in re.split(r"\s+(?:dan|serta)\s+", polos, flags=re.IGNORECASE)
        if b.strip(" ,")
    ]
    return len(bagian) == 3 and all(map(_frasa_sifat_dekoratif, bagian))


def analisis_anti_ai(teks: str) -> list[str]:
    """Kembalikan temuan gaya anti-AI per kalimat (format siap tampil/JSON)."""
    kalimat = _daftar_kalimat(teks)
    temuan: list[str] = []
    for indeks, satu_kalimat in enumerate(kalimat):
        alasan: list[str] = []
        if any(pola.search(satu_kalimat) for pola in POLA_KLISE_AI):
            alasan.append("klise pembuka AI")
        if any(pola.search(satu_kalimat) for pola in POLA_KONTRAS_BINER):
            alasan.append("kontras biner 'bukan ... melainkan ...'")
        if _ada_trinitas(satu_kalimat):
            alasan.append("trinitas kata sifat dekoratif")
        if indeks >= len(kalimat) - 2 and any(
            pola.search(satu_kalimat) for pola in POLA_PENUTUP_BROSUR
        ):
            alasan.append("penutup brosur motivator")
        for kategori in alasan:
            temuan.append(f"[{kategori}] {satu_kalimat}")
    return temuan


def audit_anti_ai(teks: str) -> list[str]:
    """Saringan gaya anti-AI MRD v0.2 Bagian 2; hanya menandai, tidak menulis ulang."""
    return analisis_anti_ai(teks)


# ---------------------------------------------------------------------------
# Pembersihan naskah & audit gaya (memakai fungsi publik parser_naskah).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KalimatPanjang:
    """Satu kalimat yang melewati batas jumlah kata."""

    teks: str
    jumlah_kata: int


@dataclass(frozen=True)
class BarisPerluCek:
    """Satu baris naskah yang mengandung tag ``[perlu cek]``."""

    baris: int
    teks: str
    potongan: str


@dataclass
class HasilUji:
    """Hasil pembersihan dan audit gaya untuk satu naskah tempelan."""

    teks_bersih: str
    status_gaya: str
    temuan_anti_ai: list[str]
    kalimat_panjang: list[KalimatPanjang]
    kata_berulang: list[tuple[str, int]]
    baris_perlu_cek: list[BarisPerluCek]
    peringatan_frontmatter: list[str]
    ada_frontmatter: bool
    metadata: dict[str, str]
    jumlah_kata: int
    jumlah_kalimat: int
    rata_kata_per_kalimat: float


def _episode_sementara(isi: str) -> Episode:
    """Bungkus teks polos agar bisa diproses fungsi publik parser_naskah."""
    return Episode(
        folder=Path("."),
        naskah=Path("."),
        metadata={},
        isi=isi,
        baris_awal_isi=1,
    )


def bersihkan_naskah(isi: str) -> str:
    """Bersihkan isi naskah menjadi teks siap VO (tanpa frontmatter/tag internal)."""
    tanpa_tag = POLA_TAG_NAPAS_VO_NOTE.sub(" ", isi or "")
    episode = _episode_sementara(tanpa_tag)
    return ekspor_teks(episode, "bacaan").strip()


def _ekstrak_frontmatter(
    teks: str,
) -> tuple[dict[str, str], str, int, list[str], bool]:
    """Ambil frontmatter bila ada; kembalikan (metadata, isi, baris_awal, peringatan, ada)."""
    baris = teks.split("\n")
    if not baris or baris[0].strip() != "---":
        return {}, teks, 1, [], False

    try:
        metadata, isi, baris_awal = pisahkan_frontmatter(teks)
    except NaskahError as exc:
        penutup = next(
            (indeks for indeks in range(1, len(baris)) if baris[indeks].strip() == "---"),
            None,
        )
        peringatan = [f"Frontmatter tidak valid: {exc}"]
        if penutup is None:
            return {}, "\n".join(baris[1:]), 2, peringatan, True
        return {}, "\n".join(baris[penutup + 1 :]), penutup + 2, peringatan, True

    return metadata, isi, baris_awal, validasi_metadata(metadata), True


def uji_naskah(teks_mentah: str) -> HasilUji:
    """Bersihkan naskah mentah dan audit gaya/anti-AI-nya tanpa mengubah isi."""
    teks = _normalisasi_newline(teks_mentah or "")
    metadata, isi, baris_awal_isi, peringatan_fm, ada_fm = (
        _ekstrak_frontmatter(teks)
    )

    teks_bersih = bersihkan_naskah(isi)
    temuan_anti_ai = audit_anti_ai(teks_bersih)

    episode_bersih = _episode_sementara(teks_bersih)
    bacaan = ekspor_teks(episode_bersih, "bacaan")
    kalimat = [
        baris.strip()
        for baris in ekspor_teks(episode_bersih, "subtitle").splitlines()
        if baris.strip()
    ]
    kata = [token.lower() for token in POLA_KATA.findall(bacaan)]

    kalimat_panjang: list[KalimatPanjang] = []
    for satu_kalimat in kalimat:
        jumlah = len(POLA_KATA.findall(satu_kalimat))
        if jumlah > BATAS_KATA_KALIMAT:
            kalimat_panjang.append(KalimatPanjang(satu_kalimat, jumlah))

    frekuensi = Counter(
        token
        for token in kata
        if len(token) >= PANJANG_MIN_KATA_ULANG and token not in KATA_UMUM
    )
    kata_berulang = [
        (token, jumlah)
        for token, jumlah in sorted(
            frekuensi.items(), key=lambda item: (-item[1], item[0])
        )
        if jumlah >= BATAS_KATA_BERULANG
    ]

    baris_mentah = teks.split("\n")
    baris_perlu_cek: list[BarisPerluCek] = []
    for temuan in cari_perlu_cek(isi, baris_awal_isi):
        if 1 <= temuan.baris <= len(baris_mentah):
            isi_baris = baris_mentah[temuan.baris - 1].strip()
        else:
            isi_baris = temuan.potongan
        baris_perlu_cek.append(
            BarisPerluCek(
                baris=temuan.baris,
                teks=isi_baris,
                potongan=temuan.potongan,
            )
        )

    jumlah_kata = len(kata)
    jumlah_kalimat = len(kalimat)
    rata_kata = (
        round(jumlah_kata / jumlah_kalimat, 1) if jumlah_kalimat else 0.0
    )

    perlu_revisi = bool(
        temuan_anti_ai
        or kalimat_panjang
        or kata_berulang
        or baris_perlu_cek
        or peringatan_fm
    )
    status_gaya = "perlu revisi" if perlu_revisi else "lolos"

    return HasilUji(
        teks_bersih=teks_bersih,
        status_gaya=status_gaya,
        temuan_anti_ai=temuan_anti_ai,
        kalimat_panjang=kalimat_panjang,
        kata_berulang=kata_berulang,
        baris_perlu_cek=baris_perlu_cek,
        peringatan_frontmatter=peringatan_fm,
        ada_frontmatter=ada_fm,
        metadata=metadata,
        jumlah_kata=jumlah_kata,
        jumlah_kalimat=jumlah_kalimat,
        rata_kata_per_kalimat=rata_kata,
    )


# ---------------------------------------------------------------------------
# Simpan hasil ke 02_kelola_konten/ & Tampilan Streamlit
# ---------------------------------------------------------------------------


def _escape_markdown(teks: str) -> str:
    """Tampilkan teks apa adanya tanpa format Markdown tak sengaja."""
    return POLA_ESCAPE_MD.sub(r"\\\1", teks)


def _simpan_ke_kelola_konten(hasil: HasilUji, draf_otak=None) -> Path:
    """Simpan naskah_vo.txt dan peta_produksi.json ke 02_kelola_konten/."""
    folder_kelola = Path("02_kelola_konten")
    folder_kelola.mkdir(parents=True, exist_ok=True)

    judul = (
        draf_otak.judul_kerja.strip()
        if draf_otak and getattr(draf_otak, "judul_kerja", "").strip()
        else hasil.metadata.get("judul", "Catatan Malam").strip() or "Catatan Malam"
    )
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", judul.lower()).strip("_")[:32] or "catatan"

    daftar_scene = []
    if draf_otak and getattr(draf_otak, "scene_video", None):
        for idx, sc in enumerate(draf_otak.scene_video, start=1):
            teks_sc = sc.teks.strip()
            subjek = sc.prompt_visual.strip()
            seed = int(
                hashlib.sha256(f"{slug}_scene_{idx}_{subjek}".encode("utf-8")).hexdigest()[:8],
                16,
            ) % 999999 + 1
            daftar_scene.append({
                "nomor": idx,
                "teks_layar": teks_sc,
                "narasi_vo": teks_sc,
                "prompt_visual": subjek,
                "seed_visual": seed,
            })
        naskah_vo = " ".join(sc["narasi_vo"] for sc in daftar_scene)
    else:
        naskah_vo = hasil.teks_bersih
        for idx, paragraf in enumerate(_paragraf_bersih(naskah_vo), start=1):
            daftar_scene.append({
                "nomor": idx,
                "teks_layar": paragraf,
                "narasi_vo": paragraf,
                "prompt_visual": "",
                "seed_visual": int(
                    hashlib.sha256(f"{slug}_scene_{idx}".encode("utf-8")).hexdigest()[:8],
                    16,
                ) % 999999 + 1,
            })

    data_produksi = {
        "judul_kerja": judul,
        "slug_episode": slug,
        "bahasa": "id",
        "tema": "quiet_midnight",
        "versi_mesin": "v4_single_track_video",
        "naskah_vo_utuh": naskah_vo,
        "audit_gaya": {
            "status_gaya": hasil.status_gaya,
            "jumlah_kata": hasil.jumlah_kata,
            "jumlah_kalimat": hasil.jumlah_kalimat,
            "rata_kata_per_kalimat": hasil.rata_kata_per_kalimat,
            "temuan_anti_ai": hasil.temuan_anti_ai,
            "kalimat_panjang": [
                {"jumlah_kata": item.jumlah_kata, "teks": item.teks}
                for item in hasil.kalimat_panjang
            ],
            "kata_berulang": [
                {"kata": kata, "jumlah": jumlah}
                for kata, jumlah in hasil.kata_berulang
            ],
            "baris_perlu_cek": [
                {"baris": item.baris, "teks": item.teks}
                for item in hasil.baris_perlu_cek
            ],
        },
        "scene_video": daftar_scene,
        "slide_carousel": [],
    }

    (folder_kelola / "naskah_vo.txt").write_text(naskah_vo, encoding="utf-8")
    (folder_kelola / "peta_produksi.json").write_text(
        json.dumps(data_produksi, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return folder_kelola


def _tampilkan_hasil(hasil: HasilUji) -> None:
    kiri, kanan = st.columns([1.1, 1], gap="large")

    with kiri:
        st.subheader("Naskah Bersih Siap VO")
        if hasil.teks_bersih:
            st.code(
                hasil.teks_bersih,
                language=None,
                wrap_lines=True,
                height=640,
            )
        else:
            st.info("Tidak ada teks bersih yang bisa ditampilkan.")

    with kanan:
        st.subheader("Audit Anti-AI & Gaya")
        if hasil.status_gaya == "lolos":
            st.success("Status: **lolos**")
        else:
            st.warning("Status: **perlu revisi**")

        if hasil.jumlah_kata:
            st.caption(
                f"{hasil.jumlah_kata} kata · {hasil.jumlah_kalimat} kalimat · "
                f"rata-rata {hasil.rata_kata_per_kalimat:.1f} kata/kalimat"
            )
        else:
            st.info("Tidak ada teks isi untuk diaudit.")

        with st.container(border=True):
            st.markdown("**Pelanggaran aturan anti-AI (MRD Bagian 2)**")
            if hasil.temuan_anti_ai:
                st.markdown(
                    "\n".join(
                        f"- {_escape_markdown(temuan)}"
                        for temuan in hasil.temuan_anti_ai
                    )
                )
            else:
                st.caption("Tidak ada kalimat yang melanggar aturan anti-AI MRD.")

        with st.container(border=True):
            st.markdown(
                f"**Kalimat terlalu panjang** (lebih dari "
                f"{BATAS_KATA_KALIMAT} kata)"
            )
            if hasil.kalimat_panjang:
                st.markdown(
                    "\n".join(
                        f"{nomor}. **{item.jumlah_kata} kata** — "
                        f"{_escape_markdown(item.teks)}"
                        for nomor, item in enumerate(
                            hasil.kalimat_panjang, start=1
                        )
                    )
                )
            else:
                st.caption("Tidak ada kalimat yang terlalu panjang.")

        with st.container(border=True):
            st.markdown(
                f"**Kata berulang teratas** "
                f"(≥ {BATAS_KATA_BERULANG}×, di luar stopword)"
            )
            if hasil.kata_berulang:
                st.markdown(
                    "\n".join(
                        f"- **{_escape_markdown(kata)}** — {jumlah}×"
                        for kata, jumlah in hasil.kata_berulang[:5]
                    )
                )
            else:
                st.caption("Tidak ada kata yang melewati batas pengulangan.")

        with st.container(border=True):
            st.markdown("**Baris mengandung `[perlu cek]`**")
            if hasil.baris_perlu_cek:
                st.markdown(
                    "\n".join(
                        f"- Baris {item.baris}: {_escape_markdown(item.teks)}"
                        for item in hasil.baris_perlu_cek
                    )
                )
            else:
                st.caption("Tidak ada baris dengan tag [perlu cek].")

        with st.container(border=True):
            st.markdown("**Peringatan frontmatter**")
            if hasil.peringatan_frontmatter:
                st.markdown(
                    "\n".join(
                        f"- {_escape_markdown(pesan)}"
                        for pesan in hasil.peringatan_frontmatter
                    )
                )
            elif hasil.ada_frontmatter:
                st.caption("Frontmatter valid; tidak ada peringatan.")
            else:
                st.caption(
                    "Frontmatter tidak disertakan; naskah diuji sebagai "
                    "teks polos."
                )


def _hapus_hasil_tersimpan() -> None:
    st.session_state.pop(KUNCI_HASIL, None)
    st.session_state.pop(KUNCI_REVISI, None)


def main() -> None:
    st.set_page_config(
        page_title="Niskala Putra — Uji Naskah & Anti-AI",
        page_icon="✍️",
        layout="wide",
    )
    st.title("Uji Gaya & Bersihkan Naskah")
    st.caption(
        "Tempel naskah mentah. Tombol kiri hanya membersihkan & mengaudit secara deterministik; "
        "tombol kanan menjalankan Otak Nalar (Loop Anti-AI) untuk merapikan tanpa menambah fakta baru."
    )

    teks_mentah = st.text_area(
        "Naskah mentah",
        key=KUNCI_INPUT,
        height=300,
        placeholder=(
            "Tempel naskah mentah di sini... "
            "(frontmatter, [jeda 1d], [napas], [vo_note], [perlu cek])"
        ),
        on_change=_hapus_hasil_tersimpan,
    )

    kol_btn1, kol_btn2 = st.columns(2, gap="medium")
    with kol_btn1:
        klik_uji = st.button(
            "Uji Gaya & Bersihkan Naskah",
            type="primary",
            use_container_width=True,
        )
    with kol_btn2:
        klik_otak = st.button(
            "Rapikan dengan Otak Nalar (Loop Anti-AI)",
            use_container_width=True,
        )

    if klik_uji:
        if not (teks_mentah or "").strip():
            _hapus_hasil_tersimpan()
            st.warning("Tempel naskah mentah terlebih dahulu sebelum menguji.")
        else:
            st.session_state.pop(KUNCI_REVISI, None)
            st.session_state[KUNCI_HASIL] = uji_naskah(teks_mentah)

    if klik_otak:
        if not (teks_mentah or "").strip():
            _hapus_hasil_tersimpan()
            st.warning("Tempel naskah mentah terlebih dahulu sebelum dirapikan.")
        else:
            root_proyek = Path(__file__).resolve().parent.parent
            if str(root_proyek) not in sys.path:
                sys.path.insert(0, str(root_proyek))
            try:
                from core_otak.otak_nalar import jalankan_otak_sinkron

                with st.spinner("Menjalankan Kurator → Penulis → Kritikus (Anti-AI)..."):
                    draf = jalankan_otak_sinkron(bahan_mentah=teks_mentah, bahasa="id")
                teks_revisi = "\n\n".join(sc.teks.strip() for sc in draf.scene_video)
                st.session_state[KUNCI_REVISI] = {
                    "draf": draf,
                    "teks_asli": teks_mentah.strip(),
                    "teks_revisi": teks_revisi,
                }
                st.session_state[KUNCI_HASIL] = uji_naskah(teks_revisi)
            except Exception as exc:
                st.error(f"Gagal menjalankan Otak Nalar: {exc}")

    hasil = st.session_state.get(KUNCI_HASIL)
    revisi = st.session_state.get(KUNCI_REVISI)

    if revisi:
        st.divider()
        st.subheader("Perbandingan: Asli vs Hasil Otak Nalar")
        kol_asli, kol_baru = st.columns(2, gap="large")
        with kol_asli:
            st.caption("Sebelum (Naskah Mentah)")
            st.code(revisi["teks_asli"], language=None, wrap_lines=True, height=260)
        with kol_baru:
            st.caption("Sesudah (Hasil Loop Anti-AI)")
            st.code(revisi["teks_revisi"], language=None, wrap_lines=True, height=260)

    if isinstance(hasil, HasilUji):
        _tampilkan_hasil(hasil)
        st.divider()
        if st.button("Simpan ke 02_kelola_konten/", use_container_width=False):
            folder = _simpan_ke_kelola_konten(
                hasil,
                draf_otak=revisi["draf"] if revisi else None,
            )
            st.success(f"Tersimpan: {folder / 'naskah_vo.txt'} dan {folder / 'peta_produksi.json'}")


if __name__ == "__main__":
    main()