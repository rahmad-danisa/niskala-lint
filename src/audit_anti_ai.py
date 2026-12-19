"""Audit anti-AI deterministik & pembersih naskah Niskala Putra.

Aturan diturunkan langsung dari ``MRD_NISKALA_PUTRA_v0.2`` Bagian 2 & 3
tanpa folder ``kartrid_aturan/`` terpisah. Modul ini murni pustaka standar +
``parser_naskah``: tidak memanggil LLM dan tidak pernah menulis ulang kata
naskah. Pembersihan hanya membuang frontmatter, heading Markdown, dan tag
internal (``[jeda ...]``, ``[napas ...]``, ``[vo_note ...]``, ``[perlu cek]``)
sehingga menghasilkan teks bersih siap VO.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

try:  # dipakai sebagai paket (src.audit_anti_ai) maupun skrip dari folder src/
    from .parser_naskah import (
        Episode,
        NaskahError,
        cari_perlu_cek,
        ekspor_teks,
        pisahkan_frontmatter,
        validasi_metadata,
    )
except ImportError:  # pragma: no cover - jalur eksekusi langsung
    from parser_naskah import (  # type: ignore[no-redef]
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
    "PANJANG_MIN_KATA_ULANG",
    "analisis_anti_ai",
    "audit_anti_ai",
    "bersihkan_naskah",
    "daftar_kalimat",
    "temuan_deterministik",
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
POLA_PERLU_CEK = re.compile(r"\[\s*perlu\s+cek\s*\]", re.IGNORECASE)
POLA_TAG_INTERNAL = re.compile(
    r"\[\s*(?:jeda|napas|vo[_\s-]?note|perlu\s+cek)\b[^\]\r\n]*\]",
    re.IGNORECASE,
)
POLA_TAG_NAPAS_VO_NOTE = re.compile(
    r"\[\s*(?:napas|vo[_\s-]?note)\b[^\]\r\n]*\]",
    re.IGNORECASE,
)
POLA_HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s+|$)")
POLA_GARIS_MD = re.compile(r"^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")

# Penanda netral pengganti [perlu cek] saat menyelaraskan kalimat mentah
# dengan kalimat bersih, agar rujukan eksternal yang SUDAH ditandai tidak
# salah dilaporkan sebagai "tanpa [perlu cek]".
_PENANDA_PERLU_CEK = "penandaperlucek"

# ---------------------------------------------------------------------------
# Saringan gaya anti-AI langsung dari MRD v0.2 Bagian 2 & 3.
# ---------------------------------------------------------------------------

POLA_KLISE_AI = tuple(
    re.compile(pola, re.IGNORECASE)
    for pola in (
        # Klise pembuka / transisi artifisial (MRD Bagian 2).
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
        # Padanan Inggris yang diblokir MRD.
        r"\bin\s+today'?s\s+fast[- ]paced\s+world\b",
        r"\blet'?s\s+dive\s+(?:in|into)\b",
        r"\bunlock\s+(?:your\s+)?(?:full\s+)?potential\b",
        r"\b(?:a|the)\s+tapestry\s+of\b",
        r"\bis\s+a?\s*testament\s+to\b",
        r"\bgame[- ]changer\b",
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
        r"\bkesimpulannya\b",
        r"\bjadi,?\s+tunggu\s+apa\s+lagi\b",
        r"\bin\s+conclusion\b",
        r"\bpada\s+akhirnya\b[^.!?]{0,80}?\bkembali\s+ke\s+diri\b",
    )
)

# Rujukan eksternal yang wajib bertanda [perlu cek] bila belum terverifikasi
# (MRD Bagian 2: Pemisahan Klaim Keagamaan & Disiplin Istilah Filsafat).
NAMA_TOKOH_FILSAFAT = (
    "Sokrates", "Socrates", "Plato", "Aristoteles", "Aristotle",
    "Epikuros", "Epicurus", "Epictetus", "Seneca", "Marcus Aurelius",
    "Thales", "Anaximander", "Anaximenes", "Pythagoras", "Heraclitus",
    "Parmenides", "Zeno", "Democritus", "Plotinus", "Augustinus",
    "Aquinas", "Descartes", "Spinoza", "Leibniz", "Locke", "Berkeley",
    "Hume", "Rousseau", "Kant", "Fichte", "Schelling", "Hegel",
    "Schopenhauer", "Nietzsche", "Kierkegaard", "Husserl", "Heidegger",
    "Sartre", "Merleau-Ponty", "Levinas", "Foucault", "Derrida",
    "Deleuze", "Lyotard", "Baudrillard", "Zizek", "Habermas",
    "Wittgenstein", "Russell", "Popper", "Kuhn", "Rawls", "Nozick",
    "Marx", "Engels", "Al-Ghazali", "Al Ghazali", "Ibnu Sina",
    "Avicenna", "Ibnu Rusyd", "Averroes", "Al-Farabi", "Ibnu Khaldun",
    "Confucius", "Kong Hu Cu", "Lao Tzu", "Buddha", "Nagarjuna",
    "Machiavelli",
)

POLA_RUJUKAN_EKSTERNAL = (
    re.compile(r"\bQS\.?\s*[A-Za-z0-9]", re.IGNORECASE),
    re.compile(r"\bAl[- ]?Qur'?an\b", re.IGNORECASE),
    re.compile(r"\b(?:Alkitab|Injil|Taurat|Zabur|Bibel)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:hadis|hadits|sunnah|fiqih|fikih|fatwa|tafsir)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:" + "|".join(re.escape(nama) for nama in NAMA_TOKOH_FILSAFAT) + r")\b",
        re.IGNORECASE,
    ),
)

_ATURAN_KLISE = "MRD v0.2 Bagian 2 - Pembersihan Klise Bahasa AI"
_ATURAN_BINER = "MRD v0.2 Bagian 2 - Anti-Pola Sintaksis Simetris"
_ATURAN_TRINITAS = "MRD v0.2 Bagian 2 - Anti-Pola Sintaksis Simetris"
_ATURAN_PENUTUP = "MRD v0.2 Bagian 2 - Penutup Tanpa Nada Brosur"
_ATURAN_RUJUKAN = "MRD v0.2 Bagian 2 - Disiplin Istilah Filsafat & Klaim Keagamaan"


def _normalisasi_newline(teks: str) -> str:
    return teks.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _episode_sementara(isi: str) -> Episode:
    """Bungkus teks polos agar bisa diproses fungsi publik parser_naskah."""
    return Episode(
        folder=Path("."),
        naskah=Path("."),
        metadata={},
        isi=isi,
        baris_awal_isi=1,
    )


def _subtitle_list(isi: str) -> list[str]:
    keluaran = ekspor_teks(_episode_sementara(isi), "subtitle")
    return [baris.strip() for baris in keluaran.splitlines() if baris.strip()]


def _pisahkan_frontmatter_aman(
    teks_norm: str,
) -> tuple[dict[str, str], str, int, list[str], bool]:
    """Ambil frontmatter dengan aman; kembalikan (metadata, isi, baris_awal, peringatan, ada)."""
    baris = teks_norm.split("\n")
    if not baris or baris[0].strip() != "---":
        return {}, teks_norm, 1, [], False

    try:
        metadata, isi, baris_awal = pisahkan_frontmatter(teks_norm)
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


def bersihkan_naskah(teks: str) -> str:
    """Bersihkan naskah menjadi teks siap VO tanpa frontmatter/tag internal.

    Frontmatter, heading Markdown, ``[jeda ...]``, ``[napas ...]``,
    ``[vo_note ...]``, dan ``[perlu cek]`` dibuang; kata-kata isi naskah tidak
    pernah diubah, diringkas, atau ditulis ulang.
    """
    teks_norm = _normalisasi_newline(teks or "")
    _, isi, _, _, _ = _pisahkan_frontmatter_aman(teks_norm)
    tanpa_tag = POLA_TAG_NAPAS_VO_NOTE.sub(" ", isi)
    return ekspor_teks(_episode_sementara(tanpa_tag), "bacaan").strip()


def daftar_kalimat(teks: str) -> list[str]:
    """Daftar kalimat dari teks (frontmatter/heading/tag internal dibuang)."""
    teks_bersih = bersihkan_naskah(teks)
    return _subtitle_list(teks_bersih)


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


def _ada_rujukan_eksternal(kalimat: str) -> bool:
    return any(pola.search(kalimat) for pola in POLA_RUJUKAN_EKSTERNAL)


def _temuan_per_kalimat(
    kalimat: list[str],
    bertanda_perlu_cek: list[bool],
) -> list[dict[str, str]]:
    pelanggaran: list[dict[str, str]] = []

    def tambah(kategori: str, aturan: str, satu_kalimat: str) -> None:
        pelanggaran.append(
            {
                "kategori": kategori,
                "kalimat": satu_kalimat,
                "aturan": aturan,
                "pesan": f"[{kategori}] {satu_kalimat}",
            }
        )

    for indeks, satu_kalimat in enumerate(kalimat):
        if any(pola.search(satu_kalimat) for pola in POLA_KLISE_AI):
            tambah("klise pembuka AI", _ATURAN_KLISE, satu_kalimat)
        if any(pola.search(satu_kalimat) for pola in POLA_KONTRAS_BINER):
            tambah(
                "kontras biner 'bukan ... melainkan ...'",
                _ATURAN_BINER,
                satu_kalimat,
            )
        if _ada_trinitas(satu_kalimat):
            tambah("trinitas kata sifat dekoratif", _ATURAN_TRINITAS, satu_kalimat)
        if indeks >= len(kalimat) - 2 and any(
            pola.search(satu_kalimat) for pola in POLA_PENUTUP_BROSUR
        ):
            tambah("penutup brosur motivator", _ATURAN_PENUTUP, satu_kalimat)
        sudah_ditandai = (
            indeks < len(bertanda_perlu_cek) and bertanda_perlu_cek[indeks]
        )
        if _ada_rujukan_eksternal(satu_kalimat) and not sudah_ditandai:
            tambah(
                "rujukan eksternal tanpa [perlu cek]",
                _ATURAN_RUJUKAN,
                satu_kalimat,
            )
    return pelanggaran


def analisis_anti_ai(teks: str) -> list[str]:
    """Kembalikan daftar temuan pelanggaran MRD Bagian 2 (format siap tampil)."""
    hasil = audit_anti_ai(teks)
    return list(hasil["temuan_anti_ai"])


def temuan_deterministik(audit: dict) -> list[str]:
    """Temuan wajib revisi dari hasil ``audit_anti_ai``: pelanggaran MRD + kalimat panjang."""
    temuan: list[str] = []
    for item in audit.get("pelanggaran_mrd", []):
        pesan = str(item.get("pesan") or "").strip()
        if pesan and pesan not in temuan:
            temuan.append(pesan)
    for item in audit.get("kalimat_panjang", []):
        pesan = str(item.get("pesan") or "").strip()
        if not pesan:
            kalimat = str(item.get("kalimat") or "").strip()
            jumlah = item.get("jumlah_kata", 0)
            pesan = f"[kalimat > {BATAS_KATA_KALIMAT} kata | {jumlah} kata] {kalimat}"
        if pesan and pesan not in temuan:
            temuan.append(pesan)
    return temuan


def audit_anti_ai(teks: str) -> dict:
    """Audit deterministik naskah mentah/bersih; hanya menandai, tidak menulis ulang.

    Mengembalikan dict terstruktur dan JSON-serializable:

    - ``status``: ``"lolos"`` atau ``"perlu revisi"``;
    - ``teks_bersih``: teks siap VO tanpa frontmatter/heading/tag internal;
    - ``ringkasan`` (serta field datar ``jumlah_kata``, ``jumlah_kalimat``,
      ``rata_kata_per_kalimat``);
    - ``pelanggaran_mrd``: daftar ``{kategori, kalimat, aturan, pesan}``;
    - ``temuan_anti_ai``: daftar string ``pesan`` pelanggaran MRD;
    - ``kalimat_panjang``: daftar ``{kalimat, jumlah_kata, pesan}`` (>28 kata);
    - ``kata_berulang``: daftar ``{kata, jumlah}`` (≥5×, di luar stopword);
    - ``perlu_cek``: daftar ``{baris, teks, potongan}`` untuk baris bertanda;
    - ``peringatan_frontmatter``, ``ada_frontmatter``, ``metadata``.
    """
    teks_norm = _normalisasi_newline(teks or "")
    metadata, isi, baris_awal_isi, peringatan_fm, ada_fm = (
        _pisahkan_frontmatter_aman(teks_norm)
    )

    # Baris [perlu cek] dihitung pada baris mentah (termasuk frontmatter).
    baris_mentah = teks_norm.split("\n")
    perlu_cek: list[dict] = []
    for temuan in cari_perlu_cek(isi, baris_awal_isi):
        if 1 <= temuan.baris <= len(baris_mentah):
            isi_baris = baris_mentah[temuan.baris - 1].strip()
        else:
            isi_baris = temuan.potongan
        perlu_cek.append(
            {
                "baris": temuan.baris,
                "teks": isi_baris,
                "potongan": temuan.potongan,
            }
        )

    teks_bersih = bersihkan_naskah(teks_norm)
    episode_bersih = _episode_sementara(teks_bersih)
    bacaan = ekspor_teks(episode_bersih, "bacaan")
    kalimat = [
        baris.strip()
        for baris in ekspor_teks(episode_bersih, "subtitle").splitlines()
        if baris.strip()
    ]
    kata = [token.lower() for token in POLA_KATA.findall(bacaan)]

    # Selaraskan kalimat bersih dengan kalimat mentah yang masih memuat
    # penanda [perlu cek], agar rujukan yang SUDAH ditandai tidak dianggap lupa.
    isi_bertanda = POLA_PERLU_CEK.sub(f" {_PENANDA_PERLU_CEK} ", isi)
    isi_bertanda = POLA_TAG_NAPAS_VO_NOTE.sub(" ", isi_bertanda)
    kalimat_bertanda = _subtitle_list(isi_bertanda)
    if len(kalimat_bertanda) == len(kalimat):
        bertanda_perlu_cek = [
            _PENANDA_PERLU_CEK in satu_kalimat.lower()
            for satu_kalimat in kalimat_bertanda
        ]
    else:  # fallback aman bila pemenggalan berbeda
        bertanda_perlu_cek = [False] * len(kalimat)

    pelanggaran_mrd = _temuan_per_kalimat(kalimat, bertanda_perlu_cek)

    kalimat_panjang: list[dict] = []
    for satu_kalimat in kalimat:
        jumlah = len(POLA_KATA.findall(satu_kalimat))
        if jumlah > BATAS_KATA_KALIMAT:
            kalimat_panjang.append(
                {
                    "kalimat": satu_kalimat,
                    "jumlah_kata": jumlah,
                    "pesan": (
                        f"[kalimat > {BATAS_KATA_KALIMAT} kata | {jumlah} kata] "
                        f"{satu_kalimat}"
                    ),
                }
            )

    frekuensi = Counter(
        token
        for token in kata
        if len(token) >= PANJANG_MIN_KATA_ULANG and token not in KATA_UMUM
    )
    kata_berulang = [
        {"kata": token, "jumlah": jumlah}
        for token, jumlah in sorted(
            frekuensi.items(), key=lambda item: (-item[1], item[0])
        )
        if jumlah >= BATAS_KATA_BERULANG
    ]

    jumlah_kata = len(kata)
    jumlah_kalimat = len(kalimat)
    rata_kata = (
        round(jumlah_kata / jumlah_kalimat, 1) if jumlah_kalimat else 0.0
    )

    perlu_revisi = bool(
        pelanggaran_mrd
        or kalimat_panjang
        or kata_berulang
        or perlu_cek
        or peringatan_fm
    )
    status = "perlu revisi" if perlu_revisi else "lolos"
    temuan_anti_ai = [item["pesan"] for item in pelanggaran_mrd]

    return {
        "status": status,
        "teks_bersih": teks_bersih,
        "ringkasan": {
            "jumlah_kata": jumlah_kata,
            "jumlah_kalimat": jumlah_kalimat,
            "rata_kata_per_kalimat": rata_kata,
        },
        "jumlah_kata": jumlah_kata,
        "jumlah_kalimat": jumlah_kalimat,
        "rata_kata_per_kalimat": rata_kata,
        "pelanggaran_mrd": pelanggaran_mrd,
        "temuan_anti_ai": temuan_anti_ai,
        "kalimat_panjang": kalimat_panjang,
        "kata_berulang": kata_berulang,
        "perlu_cek": perlu_cek,
        "peringatan_frontmatter": peringatan_fm,
        "ada_frontmatter": ada_fm,
        "metadata": metadata,
    }
