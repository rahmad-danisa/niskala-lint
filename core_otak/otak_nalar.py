import asyncio
import sys
from pathlib import Path
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic_ai import Agent, PromptedOutput
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider

from core_otak.skema import DrafProduksiVideo, HasilAudit, IntiCatatan

# Pastikan folder src/ terbaca agar audit_anti_ai dari app_ui bisa dipakai langsung
ROOT_PROYEK = Path(__file__).resolve().parent.parent
if str(ROOT_PROYEK / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_PROYEK / "src"))

try:
    from app_ui import BATAS_KATA_KALIMAT, POLA_KATA, audit_anti_ai
except ImportError:
    BATAS_KATA_KALIMAT = 28
    POLA_KATA = None
    audit_anti_ai = None

ATURAN_MRD_NISKALA = """
ATURAN WAJIB NISKALA PUTRA (MRD v0.2 Bagian 2 & 3):
- Gaya: tenang, lugas, membumi, hemat kata, dan reflektif tanpa menggurui.
- Jangkar konkret: utamakan detail nyata dari catatan mentah; jangan mengarang metafora mewah.
- DILARANG menambah fakta, dalil, ayat, hadis, hukum fiqih, nama tokoh filsafat, atau pengalaman autobiografis fiktif di luar bahan mentah. Jika ada rujukan yang belum terverifikasi, tandai dengan [perlu cek].
- DILARANG memakai klise pembuka AI: "di era yang serba cepat", "di era digital", "pernahkah kamu bertanya-tanya", "di balik hiruk-pikuk", "mari kita selami lebih dalam", "bayangkan jika".
- DILARANG pola kontras biner berulang seperti "bukan soal X, melainkan Y" atau "bukan ... melainkan ...".
- DILARANG trinitas kata sifat dekoratif (misal: "tenang, jernih, dan penuh makna").
- DILARANG penutup brosur motivator (misal: "pada akhirnya semua kembali ke diri kita").
- Panjang kalimat nyaman untuk VO: usahakan maksimal 28 kata per kalimat.
- Gunakan sudut pandang observasi yang konsisten (orang pertama "kita"/"saya" atau pengamatan faktual datar), JANGAN beralih menjadi kalimat perintah/nasihat ("Berikan...", "Tarik napas...", "Biarkan...", "Hindari...").
- Hindari personifikasi canggung (seperti "kopi menunggu jawaban") dan frasa abstrak kosong (seperti "dalam setiap interaksi", "arti pesan mengendap").
- Pertahankan kejelasan subjek-predikat; jangan memotong kata keterangan sampai kalimat terasa menggantung (misal "di malam" tanpa "hari").
""".strip()


def muat_env(path_env=".env") -> dict[str, str]:
    env = {}
    file_env = Path(path_env)
    if not file_env.exists():
        return env
    for baris in file_env.read_text(encoding="utf-8").splitlines():
        baris = baris.strip()
        if not baris or baris.startswith("#") or "=" not in baris:
            continue
        kunci, nilai = baris.split("=", 1)
        env[kunci.strip()] = nilai.strip().strip('"').strip("'")
    return env


def siapkan_daftar_model(env: dict[str, str]) -> list:
    """Fallback otomatis: Groq -> OpenRouter -> Google."""
    daftar = []
    gq_key = env.get("GROQ_API_KEY", "").strip()
    or_key = env.get("OPENROUTER_API_KEY", "").strip()
    gm_key = env.get("GEMINI_API_KEY", "").strip()

    if gq_key and "tempel_key" not in gq_key:
        model_gq = env.get("MODEL_GROQ", "openai/gpt-oss-120b").strip()
        provider_gq = OpenAIProvider(
            base_url="https://api.groq.com/openai/v1",
            api_key=gq_key,
        )
        daftar.append((f"Groq ({model_gq})", OpenAIChatModel(model_gq, provider=provider_gq)))

    if or_key and "isi_api_key" not in or_key:
        model_or = env.get("MODEL_UTAMA", "openrouter/free").strip()
        provider_or = OpenAIProvider(
            base_url="https://openrouter.ai/api/v1",
            api_key=or_key,
        )
        daftar.append((f"OpenRouter ({model_or})", OpenAIChatModel(model_or, provider=provider_or)))

    if gm_key and "isi_api_key" not in gm_key:
        model_gm = env.get("MODEL_CADANGAN", "gemini-3.1-flash-lite-preview").strip()
        provider_gm = GoogleProvider(api_key=gm_key)
        daftar.append((f"Google ({model_gm})", GoogleModel(model_gm, provider=provider_gm)))

    if not daftar:
        raise RuntimeError(
            "Tidak ada API Key valid di .env (isi GROQ_API_KEY, OPENROUTER_API_KEY, atau GEMINI_API_KEY)."
        )
    return daftar


async def jalankan_agen_dengan_fallback(
    daftar_model: list,
    output_type,
    instructions: str,
    prompt_user: str,
):
    error_terakhir = None
    for nama_jalur, model_obj in daftar_model:
        try:
            target_output = PromptedOutput(output_type) if nama_jalur.startswith("Groq") else output_type
            agen = Agent(
                model=model_obj,
                output_type=target_output,
                instructions=instructions,
            )
            hasil = await agen.run(prompt_user)
            return hasil.output
        except Exception as e:
            error_terakhir = f"[{nama_jalur}] {e}"
            print(f"  [INFO] Jalur {nama_jalur} dialihkan -> {str(e)[:120]}")
    raise RuntimeError(f"Semua jalur API gagal. Detail terakhir: {error_terakhir}")


class StateOtak(TypedDict):
    bahan_mentah: str
    aturan_kartrid: str
    bahasa: str
    inti: IntiCatatan | None
    draf: DrafProduksiVideo | None
    audit: HasilAudit | None
    jumlah_revisi: int


def _audit_deterministik_draf(draf: DrafProduksiVideo) -> list[str]:
    """Jalankan saringan kaku MRD (audit_anti_ai) + cek panjang kalimat per adegan."""
    temuan: list[str] = []
    if not draf:
        return temuan

    teks_gabung = " ".join(sc.teks.strip() for sc in draf.scene_video if sc.teks.strip())
    if audit_anti_ai is not None:
        temuan.extend(audit_anti_ai(teks_gabung))

    if POLA_KATA is not None:
        for sc in draf.scene_video:
            jumlah = len(POLA_KATA.findall(sc.teks))
            if jumlah > BATAS_KATA_KALIMAT:
                temuan.append(
                    f"[kalimat terlalu panjang: {jumlah} kata] Scene {sc.nomor}: {sc.teks}"
                )
    return temuan


def bangun_graf_otak(daftar_model: list):
    async def node_kurator(state: StateOtak) -> dict:
        print("[1/3] Agen Kurator membedah inti catatan...")
        instruksi = (
            "Kamu adalah kurator fakta lapangan. Ekstrak inti catatan mentah "
            "menjadi struktur Pemicu, Gesekan, dan Titik Jernih secara objektif. "
            "DILARANG menambah motivasi klise, dalil, tokoh, atau pengalaman di luar catatan asli."
        )
        inti = await jalankan_agen_dengan_fallback(
            daftar_model,
            IntiCatatan,
            instruksi,
            f"Bedah catatan mentah berikut:\n\n{state['bahan_mentah']}",
        )
        return {"inti": inti}

    async def node_penulis(state: StateOtak) -> dict:
        putaran = state.get("jumlah_revisi", 0)
        label_putaran = "menyusun draf awal" if putaran == 0 else f"merevisi draf (putaran {putaran})"
        print(f"[2/3] Agen Penulis {label_putaran} [{state['bahasa'].upper()}]...")

        target_bahasa = (
            "Bahasa Indonesia yang tenang, lugas, dan membumi."
            if state["bahasa"] == "id"
            else "Natural, calm, grounded English (editorial adaptation, NOT robotic literal translation)."
        )

        instruksi = (
            f"{state['aturan_kartrid']}\n\n"
            f"BAHASA OUTPUT WAJIB: {target_bahasa}\n"
            "Tugasmu adalah PARAFRASE TERARAH: rapikan kalimat dari catatan mentah agar ritmenya tenang dan enak dibacakan VO, "
            "tanpa menambah fakta, dalil, atau cerita fiktif baru. "
            "Susun menjadi 4 sampai 6 adegan yang padat dan alami. "
            "Isi `prompt_visual` dengan metafora benda fisik konkret dalam bahasa Inggris tanpa tulisan atau angka."
        )

        inti = state["inti"]
        konteks_tulis = (
            f"Judul Inti: {inti.judul_inti}\n"
            f"Pemicu: {inti.pemicu}\n"
            f"Gesekan: {'; '.join(inti.gesekan)}\n"
            f"Titik Jernih: {inti.titik_jernih}\n\n"
            f"Catatan Mentah Asli:\n{state['bahan_mentah']}"
        )

        if state.get("draf") and state.get("audit") and not state["audit"].lolos_audit:
            audit = state["audit"]
            konteks_tulis += (
                f"\n\n--- CATATAN REVISI WAJIB DARI KRITIKUS ---\n"
                f"Temuan pelanggaran: {' | '.join(audit.daftar_temuan)}\n"
                f"Instruksi perbaikan: {audit.instruksi_revisi}\n"
                "Perbaiki seluruh kalimat yang melanggar aturan tanpa mengubah inti makna asli."
            )

        draf = await jalankan_agen_dengan_fallback(
            daftar_model,
            DrafProduksiVideo,
            instruksi,
            konteks_tulis,
        )
        return {"draf": draf, "jumlah_revisi": putaran + 1}

    async def node_kritikus(state: StateOtak) -> dict:
        print("[3/3] Agen Kritikus menjalankan audit deterministik + editorial...")
        draf = state["draf"]

        # 1. Saringan deterministik Python (paksa gagal jika ada pelanggaran MRD)
        temuan_kaku = _audit_deterministik_draf(draf)
        if temuan_kaku:
            print(f"  [REVISI DETERMINISTIK] {len(temuan_kaku)} temuan aturan MRD.")
            return {
                "audit": HasilAudit(
                    lolos_audit=False,
                    daftar_temuan=temuan_kaku,
                    instruksi_revisi=(
                        "Hapus pola klise AI, pecah kalimat yang lebih dari 28 kata, "
                        "hilangkan pola kontras biner 'bukan ... melainkan ...', "
                        "dan jaga makna asli tanpa menambah fakta baru."
                    ),
                )
            }

        # 2. Jika saringan kaku bersih, lanjutkan pemeriksaan editorial LLM
        instruksi = (
            f"{state['aturan_kartrid']}\n\n"
            "Kamu adalah auditor editorial yang ketat. Periksa apakah draf video ini "
            "terdengar menggurui, menambah fakta/pengalaman di luar catatan asli, atau terasa seperti bahasa AI. "
            "Jika sudah bersih dan jujur, set `lolos_audit = True`."
        )
        isi_draf = f"Judul: {draf.judul_kerja}\n" + "\n".join(
            f"Scene {sc.nomor}: {sc.teks}" for sc in draf.scene_video
        )
        audit = await jalankan_agen_dengan_fallback(
            daftar_model,
            HasilAudit,
            instruksi,
            f"Audit draf naskah berikut:\n\n{isi_draf}",
        )
        if audit.lolos_audit:
            print("  [OK] Lolos audit deterministik & editorial!")
        else:
            print(f"  [REVISI EDITORIAL] {', '.join(audit.daftar_temuan)}")
        return {"audit": audit}

    def rute_setelah_audit(state: StateOtak) -> Literal["penulis", "__end__"]:
        audit = state.get("audit")
        if audit and not audit.lolos_audit and state.get("jumlah_revisi", 0) < 3:
            return "penulis"
        return "__end__"

    graf = StateGraph(StateOtak)
    graf.add_node("kurator", node_kurator)
    graf.add_node("penulis", node_penulis)
    graf.add_node("kritikus", node_kritikus)

    graf.add_edge(START, "kurator")
    graf.add_edge("kurator", "penulis")
    graf.add_edge("penulis", "kritikus")
    graf.add_conditional_edges("kritikus", rute_setelah_audit, {"penulis": "penulis", "__end__": END})

    return graf.compile()


async def proses_teks_dengan_otak(
    bahan_mentah: str,
    path_kartrid: str | None = None,
    bahasa: str = "id",
) -> DrafProduksiVideo:
    env = muat_env(".env")
    daftar_model = siapkan_daftar_model(env)

    # Jika path_kartrid tidak diisi atau tidak ada, pakai aturan MRD Niskala langsung.
    if path_kartrid and Path(path_kartrid).exists():
        aturan = Path(path_kartrid).read_text(encoding="utf-8")
    else:
        aturan = ATURAN_MRD_NISKALA

    aplikasi_graf = bangun_graf_otak(daftar_model)
    hasil_akhir = await aplikasi_graf.ainvoke({
        "bahan_mentah": bahan_mentah.strip(),
        "aturan_kartrid": aturan,
        "bahasa": bahasa.lower().strip(),
        "inti": None,
        "draf": None,
        "audit": None,
        "jumlah_revisi": 0,
    })
    return hasil_akhir["draf"]


def jalankan_otak_sinkron(
    bahan_mentah: str,
    path_kartrid: str | None = None,
    bahasa: str = "id",
) -> DrafProduksiVideo:
    return asyncio.run(proses_teks_dengan_otak(bahan_mentah, path_kartrid, bahasa))