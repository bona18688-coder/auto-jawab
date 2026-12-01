"""Gemini multimodal AI solver with option/essay coordinate grounding."""

from __future__ import annotations

import re
import time
from typing import Any

from PIL import Image
from pydantic import BaseModel, Field

DEFAULT_MODEL = "gemini-3.5-flash-lite"
AVAILABLE_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-carbon",
]


class ExamAIResult(BaseModel):
    """Structured answer and UI click target returned by Gemini Vision."""

    jenis_soal: str = Field(
        description="Jenis soal: 'pilihan_ganda' jika ada opsi pilihan, atau 'esai' jika berupa isian/uraian."
    )
    pertanyaan_terbaca: str = Field(
        description="Ringkasan singkat teks pertanyaan yang terlihat di layar."
    )
    jawaban: str = Field(
        default="",
        description="Satu huruf/label kapital opsi benar (misal: A, B, C, D, E) untuk pilihan ganda. Kosongkan jika esai atau opsi tanpa huruf.",
    )
    jawaban_teks: str = Field(
        default="",
        description="Untuk pilihan ganda: teks singkat opsi yang benar. Untuk esai: jawaban lengkap namun ringkas dalam 1 paragraf siap diisikan ke kotak jawaban.",
    )
    target_box_2d: list[int] = Field(
        default_factory=list,
        description=(
            "Koordinat kotak [ymin, xmin, ymax, xmax] skala 0-1000 pada gambar: "
            "untuk pilihan_ganda pada tombol/kartu/teks opsi yang benar; "
            "untuk esai tepat di bagian dalam kotak input/textarea tempat mengetik jawaban."
        ),
    )
    radio_box_2d: list[int] = Field(
        default_factory=list,
        description=(
            "Khusus pilihan_ganda: koordinat [ymin, xmin, ymax, xmax] skala 0-1000 "
            "HANYA mengelilingi lingkaran radio button, kotak centang, atau badge huruf opsi yang benar (bukan teks panjangnya). Kosongkan jika esai."
        ),
    )
    keyakinan: str = Field(
        description="Tingkat keyakinan: 'tinggi', 'sedang', atau 'rendah'."
    )
    alasan_singkat: str = Field(
        default="",
        description="Satu kalimat singkat alasan jawaban dalam Bahasa Indonesia.",
    )


def normalize_answer_label(raw_label: str, valid_labels: list[str] | None = None) -> str:
    """Extract a clean single option label (e.g. 'B') from model output."""
    cleaned = (raw_label or "").strip().upper()
    if not cleaned:
        return ""

    allowed = [lbl.strip().upper() for lbl in valid_labels if lbl.strip()] if valid_labels else []
    if allowed and cleaned in allowed:
        return cleaned

    patterns = [
        r"^(?:OPSI|PILIHAN|JAWABAN|ANSWER)?[\s:\-\(\[]*([A-Z0-9])(?:[\.\)\]:\s]|$)",
        r"\b([A-Z])\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned)
        if match:
            candidate = match.group(1)
            if not allowed or candidate in allowed:
                return candidate

    return ""


def compute_cursor_norm(
    cursor_xy: tuple[int, int] | None,
    bbox: tuple[int, int, int, int],
) -> tuple[int, int] | None:
    """Convert absolute cursor (x, y) into normalized (y_0_1000, x_0_1000) relative to bbox."""
    if cursor_xy is None:
        return None
    left, top, right, bottom = bbox
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return None
    nx = max(0, min(1000, int((cursor_xy[0] - left) / width * 1000)))
    ny = max(0, min(1000, int((cursor_xy[1] - top) / height * 1000)))
    return (ny, nx)


def box_2d_to_screen_point(
    box_2d: list[int] | None,
    bbox: tuple[int, int, int, int],
) -> tuple[int, int] | None:
    """Map normalized [ymin, xmin, ymax, xmax] (0..1000) inside capture bbox to screen (x, y)."""
    if not box_2d or len(box_2d) != 4:
        return None

    ymin, xmin, ymax, xmax = (int(v) for v in box_2d)
    ymin = max(0, min(1000, ymin))
    ymax = max(0, min(1000, ymax))
    xmin = max(0, min(1000, xmin))
    xmax = max(0, min(1000, xmax))

    if ymax <= ymin or xmax <= xmin:
        return None

    left, top, right, bottom = bbox
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return None

    cx = left + int(((xmin + xmax) / 2.0 / 1000.0) * width)
    cy = top + int(((ymin + ymax) / 2.0 / 1000.0) * height)
    return (cx, cy)


def pick_click_point(
    result: ExamAIResult,
    bbox: tuple[int, int, int, int],
) -> tuple[int, int] | None:
    """Choose the tightest UI click target: radio circle first for MC, then target_box_2d."""
    if result.jenis_soal == "pilihan_ganda":
        radio_pt = box_2d_to_screen_point(result.radio_box_2d, bbox)
        if radio_pt is not None:
            return radio_pt
    return box_2d_to_screen_point(result.target_box_2d, bbox)


def build_exam_prompt(cursor_norm: tuple[int, int] | None = None) -> str:
    """Prompt instructing Gemini to identify question type, answer, and exact click coordinates."""
    cursor_hint = ""
    if cursor_norm is not None:
        cursor_hint = (
            f"Jika terlihat lebih dari satu soal di gambar, posisi kursor pengguna berada di sekitar "
            f"koordinat (y={cursor_norm[0]}, x={cursor_norm[1]}) skala 0-1000 — utamakan soal terdekat dari titik tersebut. "
        )

    return (
        "Anda adalah asisten pembaca soal simulasi ujian di browser web. "
        "Analisis gambar tangkapan layar ini dengan cermat. "
        f"{cursor_hint}"
        "1) Tentukan 'jenis_soal': 'pilihan_ganda' jika ada opsi pilihan, atau 'esai' jika soal isian/uraian. "
        "2) Jika 'pilihan_ganda': tentukan SATU opsi paling tepat, isi 'jawaban' dengan huruf opsinya (misal 'B', kosongkan jika tanpa huruf), "
        "isi 'jawaban_teks' dengan teks opsi tersebut, WAJIB isi 'radio_box_2d' [ymin, xmin, ymax, xmax] skala 0-1000 "
        "HANYA mengelilingi lingkaran bulat radio button / checkbox / badge huruf opsi di sebelah kiri opsi yang benar (jika terlihat), "
        "dan isi 'target_box_2d' mengelilingi tombol/label opsi tersebut sebagai cadangan. "
        "3) Jika 'esai': kosongkan 'jawaban' dan 'radio_box_2d', isi 'jawaban_teks' dengan jawaban yang tepat, padat, dan jelas dalam 1 paragraf (tanpa baris baru), "
        "dan WAJIB isi 'target_box_2d' [ymin, xmin, ymax, xmax] skala 0-1000 tepat di bagian dalam kotak input/textarea tempat mengetik jawaban. "
        "4) Isi 'keyakinan' ('tinggi', 'sedang', atau 'rendah') dan 'alasan_singkat' maksimal 1 kalimat."
    )


def _is_retryable_api_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return "503" in msg or "UNAVAILABLE" in msg or "429" in msg or "RESOURCE_EXHAUSTED" in msg


def solve_from_image(
    image: Image.Image,
    api_key: str,
    model: str = DEFAULT_MODEL,
    valid_labels: list[str] | None = None,
    cursor_norm: tuple[int, int] | None = None,
    client: Any = None,
    max_retries: int = 1,
) -> ExamAIResult:
    """Send captured screen image to Gemini and return structured answer + click coordinates."""
    if client is None:
        clean_key = (api_key or "").strip()
        if not clean_key:
            raise ValueError("API Key Gemini belum diisi.")
        from google import genai

        client = genai.Client(api_key=clean_key)

    from google.genai import types

    chosen_model = (model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=ExamAIResult,
        temperature=0.0,
    )

    last_exc: Exception | None = None
    response = None
    prompt = build_exam_prompt(cursor_norm=cursor_norm)
    for attempt in range(max_retries + 1):
        try:
            response = client.models.generate_content(
                model=chosen_model,
                contents=[image, prompt],
                config=config,
            )
            break
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries and _is_retryable_api_error(exc):
                time.sleep(1.0)
                continue
            raise

    if response is None:
        assert last_exc is not None
        raise last_exc

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, ExamAIResult):
        result = parsed
    else:
        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            raise RuntimeError("Gemini tidak mengembalikan respons JSON.")
        result = ExamAIResult.model_validate_json(raw_text)

    jenis = (result.jenis_soal or "pilihan_ganda").strip().lower()
    result.jenis_soal = "esai" if "esai" in jenis or "essay" in jenis else "pilihan_ganda"

    if result.jenis_soal == "esai":
        result.jawaban = ""
    else:
        result.jawaban = normalize_answer_label(result.jawaban, valid_labels=valid_labels)

    conf = (result.keyakinan or "sedang").strip().lower()
    result.keyakinan = conf if conf in {"tinggi", "sedang", "rendah"} else "sedang"
    result.jawaban_teks = (result.jawaban_teks or "").strip()
    result.alasan_singkat = (result.alasan_singkat or "").strip()
    return result
