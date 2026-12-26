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
    buf.setData(xml.encode())
    buf.open(QIODevice.ReadOnly)
    win = QUiLoader().load(buf)
    win.resize(1200, 800)
    with patch.object(PlayerController, "_player_init_backend_or_warn", return_value=None):
        owner = PlayerController(win)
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

    try:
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
        assert win.close()
        if phase == "create":
            settle(lambda: not win.isVisible())
    finally:
        for timer in owner.findChildren(QTimer):
            timer.stop()
        owner._home_catalog_cancel_active_refresh(defer_current=False)
        owner._library_ingest_pool.waitForDone(5000)
    if phase == "restart":
        # Force deferred deletion ahead of the zero-timeout visibility work.
        win.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
    assert not errors, errors
    print("Profile checks passed", phase)


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] in ("create", "restart") and os.environ.get("OMEGA_TEST_ROOT") == str(Path.cwd()):
        run_case(sys.argv[1])
    else:
        unittest.main()
