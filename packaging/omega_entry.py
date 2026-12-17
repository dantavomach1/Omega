"""Frozen-only entry point. Normal source startup remains omega.main."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import uuid
from pathlib import Path
import sys
import traceback
import tempfile
import time
import wave
import struct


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
    from omega.paths import NATIVE_DIR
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


def play_generated_media(handle, sample: Path, *, dimensions: tuple[int, int] | None = None) -> None:
    """Prove the decoder opens the generated media and its clock advances."""
    handle.pause = True
    handle.play(str(sample))
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        duration = handle.duration
        actual_path = handle.path
        correct_file = bool(actual_path) and Path(actual_path).resolve() == sample.resolve()
        correct_duration = isinstance(duration, (float, int)) and abs(duration - 2.0) < 0.25
        correct_video = True
        if dimensions is not None:
            params = handle.video_params
            correct_video = isinstance(params, dict) and (params.get("w"), params.get("h")) == dimensions
        if correct_file and correct_duration and correct_video:
            break
        time.sleep(0.05)
    else:
        raise RuntimeError(f"Generated {sample.suffix} did not report expected media properties")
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
            raise RuntimeError(f"Generated {sample.suffix} did not stop cleanly")
        time.sleep(0.05)
    raise RuntimeError(f"Generated {sample.suffix} playback clock did not advance")


def verify_media_decode(handle, checks: list[str]) -> None:
    """Decode generated PCM and YUV4MPEG2 fixtures through null outputs."""
    with tempfile.TemporaryDirectory(prefix="omega-decode-") as directory:
        sample = Path(directory) / "test-silence.wav"
        with wave.open(str(sample), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            audio.writeframes(struct.pack("<h", 0) * 16000)
        play_generated_media(handle, sample)
        checks.append("synthetic_pcm_decode_clock")

        # Generate two seconds of small 4:2:0 YUV frames without FFmpeg,
        # copyrighted media, files from the owner's library or network access.
        video = Path(directory) / "test-pattern.y4m"
        width, height = 64, 48
        with video.open("wb") as stream:
            stream.write(b"YUV4MPEG2 W64 H48 F12:1 Ip A1:1 C420jpeg\n")
            for frame in range(24):
                stream.write(b"FRAME\n")
                stream.write(bytes([32 + frame * 8]) * (width * height))
                stream.write(bytes([128]) * (width * height // 2))
        play_generated_media(handle, video, dimensions=(width, height))
        checks.append("synthetic_yuv_video_decode_clock")


def self_test(report: Path) -> int:
    """Check bundled Qt/UI, controller import and synthetic media decode."""
    from omega.paths import APP_ROOT, FROZEN, RESOURCE_ROOT, UI_PATH, ensure_mpv_dll_on_path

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
            verify_media_decode(handle, result["checks"])
        finally:
            handle.terminate()
        win.close()
        app.quit()
        result["passed"] = True
    except Exception:
        result["error"] = traceback.format_exc()
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["passed"] else 1


def wait_for(app, condition, description: str, errors: list[str], timeout: float = 20.0) -> None:
    """Pump real Qt events until the observed condition holds, never wait indefinitely."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if errors:
            raise RuntimeError(errors[0])
        if condition():
            return
        time.sleep(0.025)
    raise RuntimeError(f"Timed out: {description}")


def startup_test(report: Path, isolated_root: Path) -> int:
    """Instantiate the real controller using disposable state and exercise startup."""
    from omega.paths import APP_ROOT, FROZEN, RESOURCE_ROOT, ensure_mpv_dll_on_path

    result = {"passed": False, "frozen": FROZEN,
              "fixture": (RESOURCE_ROOT / "PACKAGING_PROBE_ONLY").is_file(), "checks": []}
    errors = []
    previous_hook = sys.excepthook
    app = win = controller = None
    started = time.monotonic()

    def capture_error(kind, value, tb):
        errors.append("".join(traceback.format_exception(kind, value, tb)))

    def checkpoint(name):
        result["checks"].append(name)
        report.write_text(json.dumps(result, indent=2), encoding="utf-8")

    report.parent.mkdir(parents=True, exist_ok=True)
    try:
        if not FROZEN or APP_ROOT != isolated_root / "Omega" or APP_ROOT.exists():
            raise RuntimeError("Startup test requires a fresh, isolated frozen data root")
        checkpoint("fresh_isolated_data_root")
        sys.excepthook = capture_error
        ensure_mpv_dll_on_path()
        from PySide6 import QtCore, QtWidgets
        from omega.theme import apply_dark_palette
        from omega.ui_loader import load_main_window
        from omega.player.controller import PlayerController

        app = QtWidgets.QApplication([])
        apply_dark_palette(app)
        win = load_main_window()
        controller = PlayerController(win)
        win.show()
        wait_for(app, lambda: win.isVisible(), "main window show", errors)
        if controller._mpv is None or controller._mpv.player is None:
            raise RuntimeError("Real controller did not initialize its MPV backend")
        verify_loaded_mpv()
        checkpoint("real_controller_and_native_backend_initialized")

        gate = controller._viewer_profile_gate
        wait_for(app, lambda: gate is not None and gate.isVisible() and
                 controller._viewer_startup_gate_active, "profile chooser visible", errors)
        profiles = controller._viewer_profile_store.profiles()
        if len(profiles) != 1:
            raise RuntimeError("Fresh startup did not create exactly one default profile")
        button = gate.findChild(QtWidgets.QPushButton, "viewerProfileCardButton")
        if button is None or not button.isVisible() or not button.isEnabled():
            raise RuntimeError("Default profile selection button unavailable")
        button.click()
        checkpoint("default_profile_chooser_clicked")

        wait_for(app, lambda: not controller._viewer_startup_gate_active and
                 not gate.isVisible() and controller.pages.currentWidget() is controller.homePage and
                 controller.homeContent is not None and controller._home_layout is not None and
                 not controller._home_catalog_refresh_inflight and
                 not controller._home_catalog_needs_refresh and
                 controller._home_catalog_pending_result is None,
                 "profile gate released and empty Home catalog settled", errors)
        if controller._home_catalog_last_error:
            raise RuntimeError(f"Home catalog error: {controller._home_catalog_last_error}")
        if not controller.homeContent.isVisible():
            raise RuntimeError("Home content is not visible after profile selection")
        if (controller._viewer_profile_store.active_profile_id() != profiles[0]["id"] or
                not controller._viewer_profile_file.is_file() or
                not controller._viewer_profile_file.is_relative_to(APP_ROOT)):
            raise RuntimeError("Default profile state was not persisted inside the test root")
        checkpoint("profile_selected_home_catalog_settled")

        for button, page, name in (
            (controller.navSearchBtn, controller.playerPage, "navigate_to_player"),
            (controller.navHomeBtn, controller.homePage, "navigate_back_home"),
        ):
            button.click()
            wait_for(app, lambda: controller.pages.currentWidget() is page and page.isVisible(),
                     name, errors)
            checkpoint(name)
        if errors:
            raise RuntimeError(errors[0])
        result["passed"] = True
    except Exception:
        result["error"] = traceback.format_exc()
    finally:
        try:
            if controller is not None:
                for timer in controller.findChildren(QtCore.QTimer):
                    timer.stop()
                controller._home_catalog_cancel_active_refresh(defer_current=False)
                if not controller._library_ingest_pool.waitForDone(5000):
                    raise RuntimeError("Library worker did not stop")
                controller._player_remove_backend_observers()
                if controller._mpv is not None:
                    controller._mpv.player.terminate()
            if win is not None:
                win.close()
            if app is not None:
                app.quit()
        except Exception:
            result["passed"] = False
            result["shutdown_error"] = traceback.format_exc()
        if errors:
            result["passed"] = False
            result["callback_errors"] = errors
        sys.excepthook = previous_hook
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["passed"] else 1


def configure_test_environment(root: Path) -> None:
    """Before importing any Omega code, redirect test-only data and remove credentials."""
    if "omega.paths" in sys.modules:
        raise RuntimeError("Omega paths were already initialized before test isolation")
    for variable in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME"):
        os.environ[variable] = str(root)
    os.environ.pop("TMDB_READ_TOKEN", None)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

def runtime_probe_child(mode: str) -> int:
    """Guard test children may touch only a parent-authorized fresh temp fixture."""
    from omega.app.runtime_session import run_guarded
    directory = Path(os.environ.get("OMEGA_RUNTIME_PROBE_ROOT", "")).resolve()
    token = os.environ.get("OMEGA_RUNTIME_PROBE_TOKEN", "")
    if (directory.parent != Path(tempfile.gettempdir()).resolve() or
            not directory.name.startswith("omega-runtime-probe-") or
            len(token) != 32 or not all(ch in "0123456789abcdef" for ch in token) or
            not (directory / "authorization").is_file() or
            (directory / "authorization").read_text(encoding="ascii") != token):
        return 65
    root = directory / "OmegaTest"
    def launch():
        if mode == "hold":
            print("synthetic owner active", flush=True)
            (directory / "holder-ready").write_text("ready", encoding="ascii")
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                time.sleep(0.05)
            return 2
        if mode == "failure":
            raise RuntimeError("synthetic startup failure")
        if mode == "callback":
            try:
                raise ValueError("synthetic callback failure")
            except ValueError:
                sys.excepthook(*sys.exc_info())
        return 0

    def notify(title, detail):
        if title == "Omega recovery notice":
            (directory / f"recovery-{mode}.txt").write_text(detail, encoding="utf-8")

    return run_guarded(root, launch, notify)


def runtime_test(report: Path) -> int:
    """Exercise actual competing frozen processes, forced exit and restart."""
    from omega.app.runtime_session import ALREADY_RUNNING
    from omega.app.profiles import ProfileStore
    frozen = bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))
    result = {"passed": False, "frozen": frozen,
              "fixture": frozen and (Path(sys._MEIPASS) / "PACKAGING_PROBE_ONLY").is_file(), "checks": []}
    try:
        if not result["frozen"]:
            raise RuntimeError("Runtime qualification requires the frozen executable")
        with tempfile.TemporaryDirectory(prefix="omega-runtime-probe-") as directory:
            fixture = Path(directory).resolve()
            token = uuid.uuid4().hex
            (fixture / "authorization").write_text(token, encoding="ascii")
            env = os.environ.copy()
            env.update({"OMEGA_RUNTIME_PROBE_ROOT": str(fixture), "OMEGA_RUNTIME_PROBE_TOKEN": token})
            env.pop("TMDB_READ_TOKEN", None)
            root = fixture / "OmegaTest"
            journal = root / "runtime" / "session.json"
            command = [sys.executable, "--runtime-probe"]

            def run_child(mode, expected):
                proc = subprocess.run([*command, mode], cwd=fixture, env=env, check=False, timeout=20)
                if proc.returncode != expected:
                    raise RuntimeError(f"Runtime probe {mode} exited {proc.returncode}; expected {expected}")
                return json.loads(journal.read_text(encoding="utf-8"))

            holder = subprocess.Popen([*command, "hold"], cwd=fixture, env=env)
            try:
                deadline = time.monotonic() + 15
                while not (fixture / "holder-ready").exists():
                    if holder.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("Lock-holder did not start")
                    time.sleep(0.05)
                original = journal.read_bytes()
                active = json.loads(original)
                active_log = root / "logs" / active["log"]
                original_log = active_log.read_bytes()
                if active["status"] != "active":
                    raise RuntimeError("Lock-holder session was not active")
                run_child("clean", ALREADY_RUNNING)
                if (journal.read_bytes() != original or active_log.read_bytes() != original_log or
                        len(list((root / "logs").glob("startup-*.log"))) != 1):
                    raise RuntimeError("Rejected second instance altered the active journal or logs")
                result["checks"].append("second_frozen_process_refused_without_state_changes")
            finally:
                if holder.poll() is None:
                    holder.kill()
                holder.wait(timeout=15)

            recovered = run_child("clean", 0)
            if (recovered["status"] != "clean" or recovered["previous_status"] != "active" or
                    recovered["previous_log"] != active["log"] or
                    active_log.read_bytes() != original_log or
                    not (fixture / "recovery-clean.txt").is_file()):
                raise RuntimeError("Forced process exit did not preserve crash evidence and allow restart")
            result["checks"].append("os_released_lock_after_forced_exit_and_recovery_notice")
            failed = run_child("failure", 1)
            if (failed["status"] != "failed" or
                    "synthetic startup failure" not in (root / "logs" / failed["log"]).read_text(encoding="utf-8")):
                raise RuntimeError("Startup failure not classified or logged")
            result["checks"].append("failed_startup_retains_traceback")
            callbacks = run_child("callback", 0)
            if (callbacks["status"] != "completed_with_errors" or callbacks["callback_errors"] != 1 or
                    callbacks["previous_status"] != "failed" or
                    not (fixture / "recovery-callback.txt").is_file()):
                raise RuntimeError("Callback failure not retained or classified")
            result["checks"].append("callback_exception_and_prior_failure_classified")
            (fixture / "recovery-clean.txt").unlink(missing_ok=True)
            final = run_child("clean", 0)
            if final["status"] != "clean" or final["previous_status"] != "completed_with_errors":
                raise RuntimeError("Clean restart did not settle session state")
            result["checks"].append("clean_exit_after_error")

            # Verify the exact shipped ProfileStore recovers synthetic last-good data.
            profile = fixture / "synthetic-profiles.json"
            store = ProfileStore(profile, default_state_factory=lambda: {})
            store.load()
            store.active_state()["fixture_value"] = "preserved"
            store.save()
            store.active_state()["fixture_value"] = "newer"
            store.save()
            profile.write_bytes(b"{ malformed synthetic state")
            recovered_store = ProfileStore(profile, default_state_factory=lambda: {})
            recovered_store.load()
            if recovered_store.active_state().get("fixture_value") != "preserved":
                raise RuntimeError("Profile last-good state did not recover")
            recovered_store.save()
            if not list(profile.parent.glob(profile.name + ".corrupt-*")):
                raise RuntimeError("Malformed profile was not preserved")
            result["checks"].append("profile_last_good_recovery_and_corrupt_original_preserved")
            result["passed"] = True
    except Exception:
        result["error"] = traceback.format_exc()
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["passed"] else 1


def show_notice(title: str, detail: str) -> None:
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, detail, title, 0x40)
    else:
        print(f"{title}: {detail}", file=sys.stderr)


def run() -> int:
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--self-test", type=Path, metavar="REPORT_JSON")
    modes.add_argument("--startup-test", type=Path, metavar="REPORT_JSON")
    modes.add_argument("--runtime-test", type=Path, metavar="REPORT_JSON")
    modes.add_argument("--runtime-probe", choices=("hold", "clean", "failure", "callback"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.runtime_probe:
        return runtime_probe_child(args.runtime_probe) if getattr(sys, "frozen", False) else 65
    if args.runtime_test:
        with open(os.devnull, "w", encoding="utf-8") as sink:
            if sys.stdout is None:
                sys.stdout = sink
            if sys.stderr is None:
                sys.stderr = sink
            return runtime_test(args.runtime_test.resolve())
    if args.self_test or args.startup_test:
        if not getattr(sys, "frozen", False):
            return 65
        # Windowed PyInstaller programs do not normally have stdout/stderr.
        with open(os.devnull, "w", encoding="utf-8") as sink:
            if sys.stdout is None:
                sys.stdout = sink
            if sys.stderr is None:
                sys.stderr = sink
            with tempfile.TemporaryDirectory(prefix="omega-test-", ignore_cleanup_errors=True) as directory:
                isolated_root = Path(directory).resolve()
                configure_test_environment(isolated_root)
                if args.self_test:
                    return self_test(args.self_test.resolve())
                return startup_test(args.startup_test.resolve(), isolated_root)

    from omega.paths import APP_ROOT, RESOURCE_ROOT, ensure_mpv_dll_on_path
    if (RESOURCE_ROOT / "PACKAGING_PROBE_ONLY").is_file():
        return 64

    from omega.app.runtime_session import run_guarded

    def launch():
        ensure_mpv_dll_on_path()
        from omega.main import main
        return main()

    try:
        return run_guarded(APP_ROOT, launch, show_notice)
    except Exception as exc:
        show_notice("Omega startup error",
                    f"Omega could not start safely.\n\n{type(exc).__name__}: {exc}\n"
                    f"Diagnostics directory: {APP_ROOT / 'logs'}")
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
