"""Frozen-only entry point. Normal source startup remains omega.main."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import sys
import traceback
import tempfile
import time
import wave
import struct

from omega.paths import APP_ROOT, FROZEN, NATIVE_DIR, RESOURCE_ROOT, UI_PATH, ensure_mpv_dll_on_path

REQUIRED_WIDGETS = {
    "pages": "QStackedWidget",
    "homePage": "QWidget",
    "playerPage": "QWidget",
    "searchPage": "QWidget",
    "navHomeBtn": "QPushButton",
    "navSearchBtn": "QPushButton",
    "navPlayerBtn": "QPushButton",
}


def verify_loaded_mpv() -> None:
    """Verify the loaded native module comes from the bundled runtime, not ambient PATH."""
    from ctypes import wintypes
    names = {"mpv-1.dll", "mpv-2.dll", "libmpv-1.dll", "libmpv-2.dll", "mpv.dll", "libmpv.dll"}
    expected = [p.resolve() for p in NATIVE_DIR.iterdir() if p.name.lower() in names]
    if len(expected) != 1:
        raise RuntimeError("Bundled libmpv identity is ambiguous")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel.GetModuleHandleW.restype = wintypes.HMODULE
    kernel.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    kernel.GetModuleFileNameW.restype = wintypes.DWORD
    loaded = []
    for name in names:
        handle = kernel.GetModuleHandleW(name)
        if handle:
            buffer = ctypes.create_unicode_buffer(32768)
            size = kernel.GetModuleFileNameW(handle, buffer, len(buffer))
            if not size or size >= len(buffer):
                raise RuntimeError("Cannot identify loaded libmpv module")
            loaded.append(Path(buffer.value).resolve())
    if loaded != expected:
        raise RuntimeError(f"Loaded libmpv differs from bundled runtime: {loaded}")


def verify_media_decode(handle) -> None:
    """Decode a generated, silent PCM WAV with null audio output; no user media."""
    with tempfile.TemporaryDirectory(prefix="omega-decode-") as directory:
        sample = Path(directory) / "test-silence.wav"
        with wave.open(str(sample), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            audio.writeframes(struct.pack("<h", 0) * 16000)
        handle.pause = True
        handle.play(str(sample))
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            duration = handle.duration
            if isinstance(duration, (float, int)) and abs(duration - 2.0) < 0.2:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("Generated audio was not decoded with expected duration")
        handle.pause = False
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            position = handle.time_pos
            if isinstance(position, (float, int)) and position >= 0.10:
                handle.command("stop")
                close_deadline = time.monotonic() + 5
                while time.monotonic() < close_deadline:
                    if handle.idle_active:
                        return
                    time.sleep(0.05)
                raise RuntimeError("Generated audio did not stop cleanly")
            time.sleep(0.05)
        raise RuntimeError("Generated audio playback clock did not advance")


def self_test(report: Path) -> int:
    """Check bundled Qt/UI, controller import and synthetic media decode."""
    result = {"passed": False, "frozen": FROZEN, "fixture": (RESOURCE_ROOT / "PACKAGING_PROBE_ONLY").is_file(), "checks": []}
    try:
        ensure_mpv_dll_on_path()
        from PySide6 import QtWidgets
        from omega.ui_loader import load_main_window
        from omega.player.controller import PlayerController

        if not FROZEN or not UI_PATH.is_file():
            raise RuntimeError("Frozen bundle or original UI is missing")
        if APP_ROOT == RESOURCE_ROOT or APP_ROOT.is_relative_to(RESOURCE_ROOT):
            raise RuntimeError("Runtime data root overlaps bundle resources")
        result["checks"].append("paths")
        app = QtWidgets.QApplication([])
        win = load_main_window()
        for name, cls in REQUIRED_WIDGETS.items():
            if win.findChild(getattr(QtWidgets, cls), name) is None:
                raise RuntimeError(f"Required widget missing: {name} ({cls})")
        result["checks"].append("qt_ui_and_controller_import")
        import mpv
        handle = mpv.MPV(vo="null", ao="null", config=False)
        try:
            verify_loaded_mpv()
            result["checks"].append("native_mpv_initialization")
            verify_media_decode(handle)
        finally:
            handle.terminate()
        result["checks"].append("synthetic_pcm_decode_clock")
        win.close()
        app.quit()
        result["passed"] = True
    except Exception:
        result["error"] = traceback.format_exc()
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["passed"] else 1


def run() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", type=Path, metavar="REPORT_JSON")
    args = parser.parse_args()
    if args.self_test:
        # Windowed PyInstaller programs do not normally have stdout/stderr.
        with open(os.devnull, "w", encoding="utf-8") as sink:
            if sys.stdout is None:
                sys.stdout = sink
            if sys.stderr is None:
                sys.stderr = sink
            return self_test(args.self_test)

    if (RESOURCE_ROOT / "PACKAGING_PROBE_ONLY").is_file():
        return 64

    log_path = APP_ROOT / "logs" / "startup.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("w", encoding="utf-8", buffering=1) as log:
            if sys.stdout is None:
                sys.stdout = log
            if sys.stderr is None:
                sys.stderr = log
            try:
                ensure_mpv_dll_on_path()
                from omega.main import main
                main()
            except Exception:
                traceback.print_exc(file=log)
                raise
    except Exception as exc:
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(
                None, f"Omega could not start.\n\n{type(exc).__name__}: {exc}\n\nLog: {log_path}",
                "Omega startup error", 0x10,
            )
        else:
            raise
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
