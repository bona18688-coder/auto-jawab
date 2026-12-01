"""Unit tests for Gemini coordinate grounding, auto-actor, mouse hook, and terminal CLI."""

from __future__ import annotations

import json

from PIL import Image
import pytest

from ai_solver import (
    ExamAIResult,
    box_2d_to_screen_point,
    compute_cursor_norm,
    normalize_answer_label,
    pick_click_point,
    solve_from_image,
)
from main import TerminalMouseAssistant, _parse_size
from mouse_capture import MOUSE_TRIGGER_OPTIONS, compute_quick_capture_bbox, normalize_bbox


class _FakeModels:
    def __init__(self, response_obj: object) -> None:
        self._response = response_obj
        self.last_call: dict | None = None

    def generate_content(self, **kwargs):
        self.last_call = kwargs
        return self._response


class _FakeClient:
    def __init__(self, response_obj: object) -> None:
        self.models = _FakeModels(response_obj)


class _FakeResponse:
    def __init__(self, parsed=None, text: str = "") -> None:
        self.parsed = parsed
        self.text = text


@pytest.mark.parametrize(
    ("raw", "valid", "expected"),
    [
        ("B", ["A", "B", "C", "D"], "B"),
        ("opsi c.", ["A", "B", "C", "D"], "C"),
        ("Jawaban: (D)", ["A", "B", "C", "D"], "D"),
        ("Z", ["A", "B", "C", "D"], ""),
        ("", None, ""),
    ],
)
def test_normalize_answer_label(raw: str, valid: list[str] | None, expected: str) -> None:
    assert normalize_answer_label(raw, valid_labels=valid) == expected


def test_box_2d_and_cursor_norm_mapping() -> None:
    pt = box_2d_to_screen_point([200, 300, 400, 500], (100, 200, 1100, 700))
    assert pt == (500, 350)
    assert box_2d_to_screen_point([], (0, 0, 500, 500)) is None
    assert box_2d_to_screen_point([500, 500, 500, 600], (0, 0, 500, 500)) is None

    # Cursor at (600, 450) inside (100, 200, 1100, 700) -> x=50%, y=50% -> (500, 500)
    assert compute_cursor_norm((600, 450), (100, 200, 1100, 700)) == (500, 500)
    assert compute_cursor_norm(None, (0, 0, 500, 500)) is None

    # pick_click_point prefers radio_box_2d over target_box_2d for multiple-choice
    mc_res = ExamAIResult(
        jenis_soal="pilihan_ganda",
        pertanyaan_terbaca="?",
        jawaban="B",
        radio_box_2d=[100, 100, 200, 200],
        target_box_2d=[100, 100, 200, 800],
        keyakinan="tinggi",
    )
    assert pick_click_point(mc_res, (0, 0, 1000, 1000)) == (150, 150)


def test_solve_from_image_multiple_choice_and_essay() -> None:
    mc_parsed = ExamAIResult(
        jenis_soal="pilihan_ganda",
        pertanyaan_terbaca="15 + 27 = ?",
        jawaban="opsi b.",
        jawaban_teks="42",
        target_box_2d=[280, 50, 330, 80],
        keyakinan="TINGGI",
        alasan_singkat="15 + 27 = 42.",
    )
    img = Image.new("RGB", (400, 300), color="white")
    fake_client = _FakeClient(_FakeResponse(parsed=mc_parsed))
    mc_res = solve_from_image(
        img,
        api_key="dummy",
        cursor_norm=(250, 400),
        client=fake_client,
    )
    assert mc_res.jenis_soal == "pilihan_ganda"
    assert mc_res.jawaban == "B"
    assert mc_res.target_box_2d == [280, 50, 330, 80]
    assert "y=250, x=400" in fake_client.models.last_call["contents"][1]

    essay_json = json.dumps(
        {
            "jenis_soal": "esai",
            "pertanyaan_terbaca": "Apa fungsi CPU?",
            "jawaban": "A",
            "jawaban_teks": "CPU memproses instruksi dan data komputer.",
            "target_box_2d": [170, 50, 420, 800],
            "keyakinan": "tinggi",
            "alasan_singkat": "Definisi standar CPU.",
        }
    )
    essay_res = solve_from_image(img, api_key="dummy", client=_FakeClient(_FakeResponse(text=essay_json)))
    assert essay_res.jenis_soal == "esai"
    assert essay_res.jawaban == ""
    assert "CPU" in essay_res.jawaban_teks


def test_bbox_and_size_helpers() -> None:
    assert normalize_bbox((300, 400), (100, 150)) == (100, 150, 300, 400)
    assert compute_quick_capture_bbox((10, 10), (1020, 660), (0, 0, 1920, 1080)) == (0, 0, 1020, 660)
    assert _parse_size("1020x660") == (1020, 660)
    with pytest.raises(ValueError):
        _parse_size("100x100")
    assert "middle" in MOUSE_TRIGGER_OPTIONS
    assert "mouse4" in MOUSE_TRIGGER_OPTIONS


def test_terminal_assistant_apply_result_clicks_and_fills(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    clicked: list[tuple[int, int]] = []
    filled: list[tuple[str, tuple[int, int] | None]] = []

    monkeypatch.setattr("main.wait_keys_released", lambda _vks: None)
    monkeypatch.setattr("main.click_screen_point", lambda x, y: (clicked.append((x, y)), True)[1])
    monkeypatch.setattr(
        "main.fill_essay_answer",
        lambda txt, click_point=None: (filled.append((txt, click_point)), True)[1],
    )

    assistant = TerminalMouseAssistant(
        api_key="dummy",
        model="gemini-3.5-flash-lite",
        trigger_key="middle",
        quick_mode="cursor",
        box_size=(1020, 660),
        auto_fill=True,
        drag_only=False,
    )
    assistant.print_banner()

    # Multiple-choice action (prefers radio_box_2d and hides answer text in terminal by default)
    assistant._apply_result(
        ExamAIResult(
            jenis_soal="pilihan_ganda",
            pertanyaan_terbaca="2+2?",
            jawaban="B",
            jawaban_teks="4",
            radio_box_2d=[500, 500, 600, 600],
            target_box_2d=[500, 500, 600, 900],
            keyakinan="tinggi",
            alasan_singkat="2+2=4",
        ),
        bbox=(0, 0, 1000, 1000),
    )
    assert clicked == [(550, 550)]

    # Essay action
    assistant._apply_result(
        ExamAIResult(
            jenis_soal="esai",
            pertanyaan_terbaca="Jelaskan RAM.",
            jawaban="",
            jawaban_teks="RAM adalah memori sementara untuk program aktif.",
            target_box_2d=[200, 100, 400, 900],
            keyakinan="tinggi",
            alasan_singkat="Definisi RAM.",
        ),
        bbox=(0, 0, 1000, 1000),
    )
    assert filled == [("RAM adalah memori sementara untuk program aktif.", (500, 300))]

    out = capsys.readouterr().out
    assert "KOMBINASI KUNCI YANG TERSEDIA" in out
    assert "Opsi langsung dipilih di browser @ (550, 550)." in out
    assert "Jawaban langsung diisikan di browser @ (500, 300)." in out
    assert "Jawaban: B" not in out
    assert "memori sementara" not in out


def test_win32_hook_handles_64bit_lparam_without_overflow() -> None:
    import ctypes
    import sys
    import threading
    import time

    if sys.platform != "win32":
        return

    from mouse_capture import GlobalInputMonitor, _USER32

    assert _USER32 is not None
    # Directly verify 64-bit LPARAM pointer (> 2^32) does not raise OverflowError
    res = _USER32.CallNextHookEx(None, 0, 0x0200, 0x0000021AE7C8E5C0)
    assert isinstance(res, int)

    # Also test live hook with an injected mouse-move event
    mon = GlobalInputMonitor(
        "middle",
        False,
        lambda _b: None,
        lambda _p: None,
        lambda _p: None,
        lambda: None,
        lambda: None,
        lambda: None,
        lambda: False,
    )
    t = threading.Thread(target=mon.run_forever, daemon=True)
    t.start()
    time.sleep(0.15)
    assert mon._hook_active is True
    # Trigger hook callback via SetCursorPos / WM_MOUSEMOVE
    ctypes.windll.user32.SetCursorPos(100, 100)
    time.sleep(0.05)
    mon.stop()
    t.join(timeout=1.0)
    assert not t.is_alive()
