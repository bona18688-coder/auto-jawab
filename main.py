"""Zero-popup Terminal CLI: Browser-safe Mouse/Hotkey Reader + Direct Option Click & Essay Fill."""

from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path
import sys
import threading

from dotenv import load_dotenv, set_key
import pyperclip

from ai_solver import (
    DEFAULT_MODEL,
    ExamAIResult,
    compute_cursor_norm,
    pick_click_point,
    solve_from_image,
)
from auto_actor import click_screen_point, fill_essay_answer, wait_keys_released
from mouse_capture import (
    MOUSE_TRIGGER_OPTIONS,
    GlobalInputMonitor,
    VK_CONTROL,
    VK_MENU,
    clamp_bbox_to_window,
    compute_quick_capture_bbox,
    enable_dpi_awareness,
    get_target_window_bbox,
    get_virtual_screen_bounds,
    grab_screen_bbox,
)

APP_DIR = Path(__file__).resolve().parent
ENV_FILE = APP_DIR / ".env"

MODIFIER_VKS = (VK_CONTROL, VK_MENU, 0x10)


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _truncate(text: str, max_len: int = 64) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3] + "..."


def _parse_size(raw: str) -> tuple[int, int]:
    parts = raw.lower().replace(" ", "").split("x")
    if len(parts) != 2:
        raise ValueError("Format ukuran harus LEBARxTINGGI, misal 1020x660.")
    w, h = int(parts[0]), int(parts[1])
    if w < 240 or h < 180:
        raise ValueError("Ukuran minimum area tangkap adalah 240x180.")
    return (w, h)


class TerminalMouseAssistant:
    """Runs purely in the terminal and directly clicks options / types essays inside the browser."""

    def __init__(
        self,
        api_key: str,
        model: str,
        trigger_key: str,
        quick_mode: str,
        box_size: tuple[int, int],
        auto_fill: bool,
        drag_only: bool,
        show_answer: bool = False,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.trigger_key = trigger_key
        self.quick_mode = quick_mode
        self.box_size = box_size
        self.auto_fill = auto_fill
        self.drag_only = drag_only
        self.show_answer = show_answer

        self._lock = threading.Lock()
        self._busy = False
        self.monitor: GlobalInputMonitor | None = None

    def print_banner(self) -> None:
        opt = MOUSE_TRIGGER_OPTIONS[self.trigger_key]
        status_str = "AKTIF" if (self.monitor is None or self.monitor.active) else "JEDA"
        auto_str = "ON (langsung klik opsi / ketik esai di browser)" if self.auto_fill else "OFF (tampil di terminal saja)"
        quick_desc = (
            f"Area kursor ({self.box_size[0]}x{self.box_size[1]} px)"
            if self.quick_mode == "cursor"
            else "Seluruh jendela browser di bawah kursor"
        )

        print("\n" + "=" * 70)
        print("  KUNCI MOUSE AI — LANGSUNG DI BROWSER SIMULASI (TANPA POPUP)")
        print("=" * 70)
        print(f"  Status        : {status_str}")
        print(f"  Model AI      : {self.model}")
        print(f"  Auto-Klik/Isi : {auto_str}")
        print(f"  Mode 1-Klik   : {quick_desc}")
        print("-" * 70)
        print("  KOMBINASI KUNCI YANG TERSEDIA:")
        if self.drag_only:
            print(f"  * {opt.label:<30} [Tahan & Drag] : Tangkap area kotak")
        else:
            print(f"  * {opt.label:<30} [1-Klik]       : {quick_desc}")
            print(f"  * {opt.label:<30} [Tahan & Drag] : Tangkap area kotak")
        print("  * Ctrl + Alt + Q                                : Tangkap area sekitar kursor")
        print("  * Ctrl + Alt + W                                : Tangkap jendela di bawah kursor")
        print("  * F8                                            : Toggle Auto-Klik/Isi (ON/OFF)")
        print("  * F9                                            : Jeda / Aktifkan ulang listener")
        print("  * F10 atau Ctrl + C                             : Keluar")
        print("=" * 70 + "\n")

    def _is_busy(self) -> bool:
        with self._lock:
            return self._busy

    def _set_busy(self, val: bool) -> None:
        with self._lock:
            self._busy = val

    def _handle_quick(self, cursor_xy: tuple[int, int]) -> None:
        if self.quick_mode == "window":
            bbox = get_target_window_bbox(cursor_xy)
        else:
            raw_bbox = compute_quick_capture_bbox(cursor_xy, self.box_size, get_virtual_screen_bounds())
            bbox = clamp_bbox_to_window(raw_bbox, cursor_xy)
        self._start_solve(bbox, cursor_xy=cursor_xy)

    def _handle_window(self, cursor_xy: tuple[int, int]) -> None:
        bbox = get_target_window_bbox(cursor_xy)
        self._start_solve(bbox, cursor_xy=cursor_xy)

    def _handle_region(self, bbox: tuple[int, int, int, int]) -> None:
        self._start_solve(bbox, cursor_xy=None)

    def _handle_toggle_auto(self) -> None:
        self.auto_fill = not self.auto_fill
        state = "ON" if self.auto_fill else "OFF"
        print(f"[{_ts()}] Auto-Klik/Isi -> {state}")

    def _handle_toggle_active(self) -> None:
        if self.monitor is None:
            return
        self.monitor.active = not self.monitor.active
        state = "AKTIF" if self.monitor.active else "JEDA"
        print(f"[{_ts()}] Listener -> {state}")

    def _handle_quit(self) -> None:
        print(f"[{_ts()}] Menghentikan Kunci Mouse AI...")

    def _start_solve(
        self,
        bbox: tuple[int, int, int, int],
        cursor_xy: tuple[int, int] | None,
    ) -> None:
        if self._is_busy():
            return
        self._set_busy(True)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        print(f"[{_ts()}] Membaca soal ({w}x{h})...")

        def worker() -> None:
            try:
                image = grab_screen_bbox(bbox)
                c_norm = compute_cursor_norm(cursor_xy, bbox)
                result = solve_from_image(
                    image=image,
                    api_key=self.api_key,
                    model=self.model,
                    cursor_norm=c_norm,
                )
                self._apply_result(result, bbox)
            except Exception as exc:
                print(f"[{_ts()}] [ERROR] {exc}")
            finally:
                self._set_busy(False)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_result(self, result: ExamAIResult, bbox: tuple[int, int, int, int]) -> None:
        opt = MOUSE_TRIGGER_OPTIONS[self.trigger_key]
        pt = pick_click_point(result, bbox)

        if result.jenis_soal == "esai":
            answer_text = result.jawaban_teks or result.alasan_singkat
            if not answer_text:
                print(f"[{_ts()}] [ESAI] Soal/kolom esai tidak terbaca.")
                return

            if self.auto_fill:
                wait_keys_released(MODIFIER_VKS + opt.vk_codes)
                ok = fill_essay_answer(answer_text, click_point=pt)
                if ok:
                    if self.show_answer:
                        print(f"[{_ts()}] [ESAI] \"{_truncate(answer_text, 72)}\" | Diisi @ {pt}")
                    else:
                        loc = f"@ {pt}" if pt else "pada fokus aktif"
                        print(f"[{_ts()}] [ESAI] Jawaban langsung diisikan di browser {loc}.")
                    return
                pyperclip.copy(answer_text)
                print(
                    f"[{_ts()}] [ESAI] Gagal mengetik otomatis (jalankan terminal sebagai Admin); "
                    "jawaban disalin ke clipboard."
                )
                return

            pyperclip.copy(answer_text)
            print(f"[{_ts()}] [ESAI] \"{_truncate(answer_text, 78)}\" | Disalin ke clipboard")
            return

        # Multiple choice (pilihan ganda)
        label = result.jawaban or "-"
        ans_preview = f' ("{_truncate(result.jawaban_teks, 40)}")' if result.jawaban_teks else ""

        if self.auto_fill:
            if pt is not None:
                wait_keys_released(MODIFIER_VKS + opt.vk_codes)
                ok = click_screen_point(pt[0], pt[1])
                if ok:
                    if self.show_answer:
                        print(f"[{_ts()}] [PG] {label}{ans_preview} | Opsi dipilih @ {pt}")
                    else:
                        print(f"[{_ts()}] [PG] Opsi langsung dipilih di browser @ {pt}.")
                    return
                print(
                    f"[{_ts()}] [PG] Gagal klik otomatis (jalankan terminal sebagai Admin). "
                    f"Jawaban: {label}{ans_preview}"
                )
                return

            print(f"[{_ts()}] [PG] Koordinat opsi tidak terbaca — Jawaban: {label}{ans_preview}")
            return

        if result.jawaban_teks:
            pyperclip.copy(result.jawaban_teks)
        print(f"[{_ts()}] [PG] Jawaban: {label}{ans_preview} | Yakin: {result.keyakinan}")

    def run(self) -> None:
        self.monitor = GlobalInputMonitor(
            trigger_key=self.trigger_key,
            drag_only=self.drag_only,
            on_region_capture=self._handle_region,
            on_quick_capture=self._handle_quick,
            on_window_capture=self._handle_window,
            on_toggle_auto=self._handle_toggle_auto,
            on_toggle_active=self._handle_toggle_active,
            on_quit=self._handle_quit,
            busy_check=self._is_busy,
        )
        self.print_banner()
        try:
            self.monitor.run_forever()
        except KeyboardInterrupt:
            print(f"\n[{_ts()}] Keluar (Ctrl+C).")


def _resolve_api_key() -> str:
    load_dotenv(ENV_FILE)
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if key:
        return key

    print("\n[!] GEMINI_API_KEY belum diisi.")
    print("    Dapatkan API Key di: https://aistudio.google.com/apikey")
    print("    Atau salin file .env.example menjadi .env lalu isi GEMINI_API_KEY.\n")
    entered = input("Masukkan GEMINI_API_KEY: ").strip()
    if not entered:
        print("API Key kosong. Dibatalkan.", file=sys.stderr)
        sys.exit(1)

    save = input("Simpan ke .env? (y/n) [y]: ").strip().lower()
    if save in ("", "y", "ya"):
        if not ENV_FILE.exists():
            ENV_FILE.write_text("", encoding="utf-8")
        set_key(str(ENV_FILE), "GEMINI_API_KEY", entered)
    return entered


def main(argv: list[str] | None = None) -> None:
    load_dotenv(ENV_FILE)
    default_mouse = os.getenv("MOUSE_KEY") or "middle"
    if default_mouse not in MOUSE_TRIGGER_OPTIONS:
        default_mouse = "middle"
    default_model = os.getenv("GEMINI_MODEL") or DEFAULT_MODEL

    parser = argparse.ArgumentParser(
        description="Kunci Mouse AI (Mode Terminal tanpa popup) untuk memilih opsi & mengisi esai langsung di browser."
    )
    parser.add_argument(
        "--mouse",
        choices=list(MOUSE_TRIGGER_OPTIONS.keys()),
        default=default_mouse,
        help="Tombol kunci mouse utama (default: middle)",
    )
    parser.add_argument("--model", default=default_model, help=f"Model Gemini (default: {default_model})")
    parser.add_argument(
        "--mode",
        choices=["cursor", "window"],
        default="cursor",
        help="Target 1-klik mouse: 'cursor' (area sekitar kursor) atau 'window' (jendela browser di bawah kursor)",
    )
    parser.add_argument("--size", default="1020x660", help="Ukuran kotak tangkap mode cursor (default: 1020x660)")
    parser.add_argument("--no-auto", action="store_true", help="Tampilkan jawaban di terminal saja tanpa auto-klik/isi")
    parser.add_argument("--drag-only", action="store_true", help="Abaikan 1-klik; hanya aktif saat mouse di-drag")
    parser.add_argument("--show-answer", action="store_true", help="Tampilkan juga teks jawaban di terminal saat auto-klik aktif")
    args = parser.parse_args(argv)

    enable_dpi_awareness()
    api_key = _resolve_api_key()
    box_size = _parse_size(args.size)

    app = TerminalMouseAssistant(
        api_key=api_key,
        model=args.model,
        trigger_key=args.mouse,
        quick_mode=args.mode,
        box_size=box_size,
        auto_fill=not args.no_auto,
        drag_only=args.drag_only,
        show_answer=args.show_answer,
    )
    app.run()


if __name__ == "__main__":
    main()
