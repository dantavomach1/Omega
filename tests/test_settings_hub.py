"""Offscreen Qt tests with a disposable in-memory controller and no player or media."""
from __future__ import annotations

from copy import deepcopy
from importlib.util import find_spec
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
HAS_QT = find_spec("PySide6") is not None
if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QWidget
    from omega.ui.theme_browser import PRESETS, THEME_CATEGORIES
    from omega.ui.settings_hub import SettingsHub, SECTIONS


@unittest.skipUnless(HAS_QT, "Install PySide6 to run the settings UI tests")
class SettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def defaults(name="Aurora"):
        return dict(preset=name, colors=deepcopy(PRESETS[name]["colors"]),
                    glass=dict(transparency=75, blur_strength=10, radius=15),
                    typography=dict(family="Sans", weight=500, scale=115, density="Large"),
                    intro_animation=dict(style="Minimal Fade", enabled=True, play_once=True, duration="Fast"),
                    background=dict(presentation=dict(image_fit="contain", video_fit="contain", anchor="center"),
                                    pages=dict(home={"image": "sample"}, search={}, player={}),
                                    **{"global": {"image": "keep-me"}}))

    def setUp(self):
        h = self.host = Mock()
        h._home_state = {}
        h._personalization_default = self.defaults
        h._personalization = self.defaults()
        h._personalization["glass"]["radius"] = 39
        h._viewer_active_profile_record.return_value = dict(id="first", name="Primary")
        h._viewer_profile_current_preferences.return_value = dict(default_page="home", hero_auto_rotate=True,
            remember_search_filters=True, allow_background_video=True, show_continue_watching=True,
            show_saved_mixes=True, show_recently_watched=True, show_recently_added=True)
        h._segment_skip_store.get_auto_skip.return_value = False
        h._typography_settings.return_value = h._personalization["typography"]
        h._intro_animation_settings.return_value = h._personalization["intro_animation"]
        h._settings_build_changelog_panel.return_value = QWidget()
        self.hub = SettingsHub(h, "test", [[("contain", "Fit")], [("contain", "Fit")], [("center", "Center")]])
        self.hub.resize(1030, 720)
        self.hub.show()
        self.hub.open_section("themes")
        self.app.processEvents()
        self.b = self.hub.browser

    def tearDown(self):
        self.hub.close()
        self.hub.deleteLater()
        self.app.processEvents()

    def test_preview_apply_undo(self):
        original = deepcopy(self.host._personalization)
        self.b.cards["Rose Theater"].click()
        self.assertEqual(self.host._personalization, original)
        self.host._personalization_apply_current_theme.assert_not_called()
        self.b.apply.click()
        self.host._personalization_apply_current_theme.assert_called_once_with(user_edit=True)
        updated = self.host._personalization
        self.assertEqual(updated["preset"], "Rose Theater")
        for key in ("background", "typography", "intro_animation"):
            self.assertEqual(updated[key], original[key])
        updated["typography"]["scale"] = 98
        self.b.undo.click()
        original["typography"]["scale"] = 98
        self.assertEqual(self.host._personalization, original)

    def test_profile_switch_discards_undo_and_draft(self):
        self.b.cards["Gilded Noir"].click()
        self.b.apply.click()
        self.hub.open_section("fonts")
        self.hub.scale.setValue(129)
        self.host._viewer_active_profile_record.return_value = dict(id="second", name="Guest")
        self.host._personalization = self.defaults("Slate Neon")
        self.hub.sync()
        self.assertIsNone(self.hub.previous)
        self.assertEqual(self.b.selected, "Slate Neon")
        self.assertFalse(self.hub.font_dirty)
        self.assertEqual(self.hub.scale.value(), 115)

    def test_filter_reflows_and_resets(self):
        for key in THEME_CATEGORIES:
            self.b.category.setCurrentIndex(self.b.category.findData(key))
            self.assertEqual(set(self.b.matches), {n for n, t in PRESETS.items() if t["category"] == key})
        self.b.clear_filters()
        self.b.search.setText("gIlDeD nOiR")
        self.assertEqual(self.b.matches, ["Gilded Noir"])
        self.assertEqual(self.b.grid.itemAtPosition(0, 0).widget().name, "Gilded Noir")
        self.b.search.setText("no such theme XYZ")
        self.assertTrue(self.b.empty.isVisible())
        self.b.empty.click()
        self.assertEqual(len(self.b.matches), len(PRESETS))

    def test_pages_reach_every_theme(self):
        seen = set()
        for _ in range(len(PRESETS)):
            seen.update(n for n, card in self.b.cards.items() if card.isVisible())
            if not self.b.forward.isEnabled():
                break
            self.b.forward.click()
            self.app.processEvents()
        self.assertEqual(seen, set(PRESETS))
        self.assertFalse(self.b.forward.isEnabled())

    def test_responsive_sections(self):
        for width in (480, 820, 1250, 1760):
            self.hub.resize(width, 600)
            for key in SECTIONS:
                self.hub.open_section(key)
                self.app.processEvents()
                self.assertEqual(self.hub.picker.isVisible(), width < 800)
                view = self.hub.stack.currentWidget()
                self.assertEqual(view.horizontalScrollBar().maximum(), 0, (key, width))
                self.assertFalse(view.grab().isNull())
        self.assertEqual(self.b.columns, 5)

    def test_wide_shell_is_centered_and_expands(self):
        shell = self.hub.sidebar.parentWidget()
        for width in (1200, 1920, 2560, 880):
            self.hub.resize(width, 820)
            self.app.processEvents()
            self.assertEqual(shell.width(), min(width, 1550))
            self.assertLessEqual(abs(shell.x() * 2 + shell.width() - width), 1)
            self.assertGreaterEqual(self.hub.stack.width(), shell.width() - 254)

    def test_preferences_and_skip_have_one_writer(self):
        self.hub.preferences["show_saved_mixes"].click()
        self.host._home_state_save.assert_called_once_with(force=True)
        self.assertFalse(self.host._home_state["profile_preferences"]["show_saved_mixes"])
        self.hub.open_section("playback")
        self.hub.skips["intro"].click()
        self.host._player_toggle_auto_skip.assert_called_once_with("intro", True)
        self.hub.sync()
        self.host._player_toggle_auto_skip.assert_called_once()

    def test_background_and_glass_are_scoped(self):
        self.hub.open_section("background")
        self.hub.scope.setCurrentIndex(self.hub.scope.findData("home"))
        self.hub._file("image", clear=True)
        cfg = self.host._personalization
        self.assertEqual(cfg["background"]["global"]["image"], "keep-me")
        self.assertEqual(cfg["background"]["pages"]["home"]["image"], "")
        self.hub.glass["radius"][0].setValue(21)
        self.assertEqual(cfg["glass"]["radius"], 21)
        self.host._glass_apply_surface_chrome.assert_called_once()

    def test_intro_and_typography_explicit_save(self):
        self.hub.open_section("intro")
        self.hub.once.click()
        self.hub.intro_save.click()
        self.host._personalization_save.assert_called_once_with(force=True)
        self.assertFalse(self.host._personalization["intro_animation"]["play_once"])
        self.hub.open_section("fonts")
        self.hub.scale.setValue(102)
        self.assertEqual(self.host._personalization["typography"]["scale"], 115)
        self.hub.font_save.click()
        self.assertEqual(self.host._personalization["typography"]["scale"], 102)
