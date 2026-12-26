"""Exercise the real profile, navigation and theme paths with disposable Qt state."""
from __future__ import annotations

import ast
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]


@unittest.skipUnless(find_spec("PySide6"), "Requires PySide6 for the controller integration test")
class ProfileIntegration(unittest.TestCase):
    def test_new_viewer_and_persisted_themes(self):
        with tempfile.TemporaryDirectory() as work:
            for phase in ("create", "restart"):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen", OMEGA_TEST_ROOT=str(Path(work).resolve()))
                env.pop("TMDB_READ_TOKEN", None)
                result = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), phase], cwd=work,
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("Profile checks passed", result.stdout)


def with_player_controls(xml):
    """The packaging window normally includes only Play and Stop."""
    controls = {
        "QPushButton": ("playerPrevBtn", "playerBackBtn", "playerFwdBtn", "playerNextBtn",
                        "playerMuteBtn", "playerCloseBtn", "playerFullscreenBtn"),
        "QSlider": ("playerSeekSlider", "playerVolumeSlider"),
        "QLabel": ("playerTimeLabel", "label_7"),
        "QComboBox": ("playerAudioBox", "playerSubtitlesBox"),
    }
    extra = ""
    for kind, names in controls.items():
        for name in names:
            prop = '<property name="orientation"><enum>Qt::Horizontal</enum></property>' if kind == "QSlider" else ""
            extra += f'<item><widget class="{kind}" name="{name}">{prop}</widget></item>'
    last = '<item><widget class="QPushButton" name="playerStopBtn"/></item>'
    return xml.replace(last, last + extra)


def check_window_sizes(win, owner, settle):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    bar = owner.playerControlsBar
    for width, mode in ((760, "compact"), (1280, "stacked"), (2400, "inline"), (760, "compact")):
        owner._nav_go_settings()
        win.resize(width, 720)
        settle(lambda: win.width() == width and owner._settings_hub.isVisible())
        assert win.minimumSizeHint().width() <= 760
        assert owner._settings_hub.picker.isVisible() == (width == 760)
        owner._nav_go_player()
        settle(lambda: bar.isVisible() and owner._player_controls_bar_layout_mode == mode
               and not owner._player_resize_debounce.isActive())
        # Budget for the worst case even without playing media.
        owner._player_skip_intro_btn.show()
        owner._player_skip_outro_btn.show()
        settle(lambda: bar.minimumSizeHint().width() <= bar.width())
        assert win.width() == width
        assert bar.minimumSizeHint().height() <= bar.height()
        host = owner.playerSeekSlider.parentWidget()
        rects = []
        for control in host.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            rect = control.geometry()
            assert control.isVisible() and host.rect().contains(rect), (mode, control.objectName(), rect)
            assert not any(rect.intersects(other) for other in rects), (mode, rect)
            rects.append(rect)
        assert len(rects) == 20, (mode, len(rects))
    owner._nav_go_settings()


def run_case(phase):
    from PySide6.QtCore import QBuffer, QEvent, QIODevice, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtUiTools import QUiLoader
    from PySide6.QtWidgets import QApplication, QPushButton

    sys.path.insert(0, str(REPO.parent))
    import omega.paths as paths

    # Only the parent test creates this fresh working directory. Change the
    # module constants before anything imports the library or the controller.
    root = Path.cwd()
    paths.APP_ROOT = root
    paths.MEDIA_DIR = root / "Media"
    paths.SHOWS_DIR = paths.MEDIA_DIR / "Shows"
    paths.CONFIG_DIR = root / "config"
    paths.SOURCES_PATH = paths.CONFIG_DIR / "sources.json"
    from omega.player.controller import PlayerController
    from omega.theme import apply_dark_palette

    errors = []
    def capture_error(*exc):
        errors.append("".join(traceback.format_exception(*exc)))
        sys.__excepthook__(*exc)

    sys.excepthook = capture_error
    app = QApplication([])
    apply_dark_palette(app)
    fixture = ast.parse((REPO / "packaging/windows_packaging_probe.py").read_text(encoding="utf-8"))
    xml = next(ast.literal_eval(n.value) for n in fixture.body
               if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "FIXTURE_UI")
    # Exercise the actual navigation rail. The packaging fixture normally
    # omits topRegion, which is the rail's host in the original Designer UI.
    xml = xml.replace('name="centralwidget"', 'name="topRegion"')
    buf = QBuffer()
    buf.setData(with_player_controls(xml).encode())
    buf.open(QIODevice.ReadOnly)
    win = QUiLoader().load(buf)
    win.resize(1200, 800)
    with patch.object(PlayerController, "_player_init_backend_or_warn", return_value=None):
        owner = PlayerController(win)
    # Production diagnostics are normally quiet and the filter catches
    # exceptions internally. Treat those diagnostics as test failures too.
    def record_diagnostic(*args):
        message = " ".join(map(str, args))
        if "[EVT][ERR]" in message:
            errors.append(message + traceback.format_exc())

    owner._dprint = record_diagnostic
    gate = owner._viewer_profile_gate
    store = owner._viewer_profile_store
    assert store.path.is_relative_to(root)

    def settle(condition):
        until = time.monotonic() + 25
        while True:
            app.processEvents()
            assert not errors, errors
            if condition():
                return
            assert time.monotonic() < until, "Qt state did not settle"
            time.sleep(.02)

    def open_viewer(index, preset):
        gate._card_buttons[index].click()
        settle(lambda: not owner._viewer_startup_gate_active and not gate.isVisible())
        assert owner._viewer_active_profile_id == store.profiles()[index]["id"]
        assert owner._personalization["preset"] == preset, owner._personalization["preset"]
        nav = {b.text(): b for b in win.findChildren(QPushButton, "topNavBtn")}
        assert nav["Home"].property("active")
        nav["Settings"].click()
        settle(lambda: owner.pages.currentWidget() is owner.searchPage)
        assert [n for n,b in nav.items() if b.property("active")] == ["Settings"]
        hub = owner._settings_hub
        hub.open_section("themes")
        assert hub.browser.active == hub.browser.selected == preset
        assert hub.previous is None
        return hub

    win.show()
    settle(gate.isVisible)
    if phase == "create":
        hub = open_viewer(0, "Aurora")
        art = root / "first.png"
        image = QImage(16, 16, QImage.Format_RGB32)
        image.fill(0x24567A)
        assert image.save(str(art))
        owner._personalization["background"]["global"]["image"] = str(art)
        hub.browser.select("Ivory Afterglow")
        hub.browser.apply.click()
        assert owner._personalization["preset"] == "Ivory Afterglow"
        assert store.active_profile()["background_path"] == str(art)
        owner._viewer_show_startup_gate()
        gate._card_buttons[-1].click()
        settle(lambda: len(store.profiles()) == 2)
        fresh = store.profiles()[1]
        assert not fresh["background_path"] and not fresh["avatar_art_path"]
        assert owner._viewer_resolve_profile_background_path(fresh) != art
        hub = open_viewer(1, "Aurora")
        assert not owner._personalization["background"]["global"]["image"]
        assert owner._app_customization == owner._app_customization_default("Aurora")
        hub.browser.select("Midnight OLED")
        hub.browser.apply.click()
        assert store.active_state()["personalization"]["preset"] == "Midnight OLED"
    else:
        open_viewer(1, "Midnight OLED")
        owner._viewer_show_startup_gate()
        open_viewer(0, "Ivory Afterglow")
        assert owner._personalization["background"]["global"]["image"] == str(root / "first.png")
    shutdown = owner._shutdown
    if phase == "create":
        check_window_sizes(win, owner, settle)
        # Exercise the production aboutToQuit path, without stopping timers
        # or cancelling the worker manually before closing the window.
        QTimer.singleShot(0, win.close)
        QTimer.singleShot(5000, lambda: app.exit(3))
        assert app.exec() == 0
        assert shutdown.is_set()
    else:
        assert win.close()
        assert not shutdown.is_set()  # hiding alone is reversible
    win.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert shutdown.is_set()
    assert not errors, errors
    print("Profile checks passed", phase)


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] in ("create", "restart") and os.environ.get("OMEGA_TEST_ROOT") == str(Path.cwd()):
        run_case(sys.argv[1])
    else:
        unittest.main()
