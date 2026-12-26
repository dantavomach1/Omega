"""The settings surface. Persistence and media operations stay in PlayerController."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QSize, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from omega.ui.customization_studio import FocusSafeComboBox, PageLayoutMiniPreview, PassiveWheelSlider
from omega.ui.theme_browser import Panorama, SectionChoice, ThemeBrowser, PRESETS, ink, with_preset


# Icons share a 24-unit grid. The settings strip has its own contrast-safe palette
# so even an unusually light/dark custom accent cannot hide its controls.
SECTIONS = {
    "settings": ("General", "M4 6H8 M12 6H20 M8 4H12V8H8Z M4 17H13 M17 17H20 M13 15H17V19H13Z"),
    "themes": ("Themes", "M12 3a9 9 0 1 0 0 18c5 0-2-7 5-7s4-11-5-11 M7 11h.5 M10 7.5h.5 M15 8h.5"),
    "background": ("Background", "M3 4H21V20H3Z M4 17L9 12L13 16L17 11L21 16 M15 8h.5"),
    "fonts": ("Typography", "M4 7V4H20V7 M12 4V20 M8 20H16"),
    "layout": ("Layout", "M3 4H21V20H3Z M3 10H21 M10 10V20"),
    "intro": ("Startup", "M5 4L18 12L5 20Z M21 5V19"),
    "playback": ("Playback", "M3 4H21V17H3Z M8 21H16 M10 8L14 10.5L10 13Z"),
    "library": ("Library", "M4 4V20 M9 4V20 M14 5L18 4L21 19L17 20Z"),
    "about": ("About", "M12 3a9 9 0 1 0 .01 0 M12 11V16 M12 7.5V8"),
}


def icon(path):
    svg = f'<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path fill="none" stroke="#b8ccdf" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7" d="{path}"/></svg>'
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pix)


def label(text="", role=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(True)
    return widget


def button(text, callback, role=""):
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(lambda checked=False: callback())
    return widget


def combo(options):
    widget = SectionChoice()
    for value, text in options:
        widget.addItem(text, value)
    widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    widget.setMinimumWidth(125)
    widget.setMaximumWidth(240)
    return widget


def choose(widget, value):
    with QSignalBlocker(widget):
        widget.setCurrentIndex(max(0, widget.findData(value)))


class Switch(QCheckBox):
    def __init__(self):
        super().__init__()
        self.setFixedSize(48, 32)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor("#ffffff") if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor("#75ddd1" if self.isChecked() else "#49556b"))
        p.drawRoundedRect(QRectF(3, 4, 42, 24), 12, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#102536" if self.isChecked() else "#ffffff"))
        p.drawEllipse(QRectF(24 if self.isChecked() else 6, 7, 18, 18))
        p.end()


class Group(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("group")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 2, 16, 2)
        self.box.setSpacing(0)

    def row(self, name, control, hint=""):
        if self.box.count():
            line = QFrame()
            line.setObjectName("rule")
            line.setFixedHeight(1)
            self.box.addWidget(line)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.setContentsMargins(0, 11, 0, 11)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        texts.addWidget(label(name, "rowName"))
        note = label(hint, "muted")
        if hint:
            texts.addWidget(note)
        row.addLayout(texts, 1)
        control.setAccessibleName(name)
        row.addWidget(control, 1 if isinstance(control, FocusSafeComboBox) else 0)
        self.box.addLayout(row)
        return note


class LayoutMap(PageLayoutMiniPreview):
    """Scale the stored layout to the available space without debug labels."""
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#111a28"))
        p.drawRoundedRect(QRectF(self.rect()), 13, 13)
        x_unit = (self.width()-28) / max(1, self._canvas_cols)
        rows = max((int(i["y"]) + int(i["h"]) for i in self._items), default=1)
        y_unit = (self.height()-28) / max(1, rows)
        font = QFont(self.font())
        font.setPixelSize(13)
        p.setFont(font)
        for item in self._items:
            key = str(item["component"])
            if key.startswith("spacer"):
                continue
            area = QRectF(14+item["x"]*x_unit, 14+item["y"]*y_unit, item["w"]*x_unit, item["h"]*y_unit)
            area.adjust(2, 2, -2, -2)
            if area.width() <= 0 or area.height() <= 0:
                continue
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#263850"))
            p.drawRoundedRect(area, 6, 6)
            if area.height() >= 15 and area.width() >= 45:
                p.setPen(QColor("#edf3fc"))
                text = p.fontMetrics().elidedText(self._component_labels.get(key, key), Qt.ElideRight, int(area.width()-14))
                p.drawText(area, Qt.AlignCenter, text)
        p.end()


class SettingsHub(QWidget):
    def __init__(self, host, version, background_choices):
        super().__init__()
        self.host = host
        self.version = version
        self.background_choices = background_choices
        self.profile_id = None
        self.previous = None
        self.pages = {}
        self.buttons = {}
        self.setObjectName("omegaPreferences")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(STYLE)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        shell = QWidget()
        shell.setMaximumWidth(1550)
        root.setSpacing(0)
        root.addStretch()
        root.addWidget(shell, 1)
        root.addStretch()
        outer = QHBoxLayout(shell)
        outer.setSpacing(0)
        outer.setContentsMargins(0, 0, 0, 0)
        self.sidebar = QScrollArea()
        self.sidebar.setFixedWidth(202)
        self.sidebar.setWidgetResizable(True)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sidebar.setFrameShape(QFrame.NoFrame)
        rail = QFrame()
        rail.setObjectName("sidebar")
        self.sidebar.setWidget(rail)
        nav = QVBoxLayout(rail)
        nav.setContentsMargins(13, 22, 13, 16)
        nav.setSpacing(4)
        nav.addWidget(label("  Settings", "navTitle"))
        nav.addSpacing(14)
        self.picker = combo([(key, val[0]) for key, val in SECTIONS.items()])
        self.picker.setAccessibleName("Settings section")
        self.picker.setMaximumWidth(300)
        self.picker.currentIndexChanged.connect(lambda: self.open_section(self.picker.currentData()))
        for key, (name, path) in SECTIONS.items():
            if key in ("themes", "playback"):
                nav.addSpacing(12)
                nav.addWidget(label("   " + ("APPEARANCE" if key == "themes" else "MEDIA"), "caption"))
                nav.addSpacing(3)
            btn = button("  " + name, lambda k=key: self.open_section(k), "nav")
            btn.setIcon(icon(path))
            btn.setIconSize(QSize(19, 19))
            btn.setCheckable(True)
            self.buttons[key] = btn
            nav.addWidget(btn)
        nav.addStretch()
        nav.addSpacing(10)
        nav.addWidget(label("   OMEGA    /    " + version, "caption"))
        outer.addWidget(self.sidebar)
        content = QWidget()
        self.content = QVBoxLayout(content)
        self.content.setSpacing(12)
        self.content.addWidget(self.picker)
        self.stack = QStackedWidget()
        self.content.addWidget(self.stack, 1)
        outer.addWidget(content, 1)
        self._resize_shell()
        self.open_section("settings")

    def _resize_shell(self):
        compact = self.width() < 800
        self.sidebar.setVisible(not compact)
        self.picker.setVisible(compact)
        gap = 13 if compact else 26
        self.content.setContentsMargins(gap, 14 if compact else 20, gap, 12)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_shell()

    def open_section(self, key):
        if key not in SECTIONS:
            key = "settings"
        if key not in self.pages:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            page = QWidget()
            page.setMaximumWidth(1296)
            lay = QVBoxLayout(page)
            lay.setContentsMargins(1, 1, 9, 12)
            lay.setSpacing(12)
            lay.addWidget(label(SECTIONS[key][0], "pageTitle"))
            getattr(self, "_build_" + key)(lay)
            lay.addStretch(1)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
            self.pages[key] = scroll
        self.stack.setCurrentWidget(self.pages[key])
        choose(self.picker, key)
        for name, btn in self.buttons.items():
            btn.setChecked(name == key)
        if key == "library":
            self.host._settings_refresh_overview(force=True)
        self.sync()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync()

    def sync(self):
        h = self.host
        cfg = h._personalization
        owner = h._viewer_active_profile_record()
        identity = owner.get("id")
        reset = identity != self.profile_id
        if reset:
            self.previous = None
            self.profile_id = identity
        self.profile.setText(str(owner.get("name") or "Primary"))
        self.banner.set_palette(cfg["preset"], cfg["colors"])
        self.appearance.setText(str(cfg["preset"]))
        prefs = h._viewer_profile_current_preferences()
        choose(self.start, prefs["default_page"])
        for name, control in self.preferences.items():
            with QSignalBlocker(control):
                control.setChecked(prefs[name])
        if "themes" in self.pages:
            self.browser.sync(cfg, self.previous is not None, reset=reset)
        if "playback" in self.pages:
            for kind, control in self.skips.items():
                with QSignalBlocker(control):
                    control.setChecked(h._segment_skip_store.get_auto_skip(kind))
        if "background" in self.pages:
            self._sync_background()
        if "fonts" in self.pages and (reset or not self.font_dirty):
            self._load_fonts(h._typography_settings())
        if "intro" in self.pages and (reset or not self.intro_dirty):
            self._load_intro(h._intro_animation_settings())
        if "layout" in self.pages:
            self._show_layout()

    def group(self, layout, title):
        layout.addSpacing(3)
        layout.addWidget(label(title, "sectionTitle"))
        group = Group()
        layout.addWidget(group)
        return group

    def _build_settings(self, lay):
        self.banner = Panorama()
        block = QVBoxLayout(self.banner)
        block.setContentsMargins(21, 16, 18, 16)
        block.setSpacing(5)
        block.addWidget(label("ACTIVE PROFILE", "eyebrow"))
        self.profile = label("", "feature")
        block.addWidget(self.profile)
        block.addSpacing(4)
        block.addWidget(button("Switch profile", self.host._viewer_show_startup_gate), 0, Qt.AlignLeft)
        lay.addWidget(self.banner)
        general = self.group(lay, "Preferences")
        self.start = combo([("home", "Home"), ("library", "Library"), ("mylist", "My List")])
        general.row("Start on", self.start, "First page after choosing your profile")
        self.start.activated.connect(lambda: self._preference("default_page", self.start.currentData()))
        self.appearance = general.row("Theme", button("Browse themes", lambda: self.open_section("themes")), "Current")
        self.preferences = {}
        for name, title in (("remember_search_filters", "Remember search filters"),
                            ("allow_background_video", "Play background videos")):
            self._add_pref(general, name, title)
        home = self.group(lay, "Home")
        for name, title in (("hero_auto_rotate", "Rotate featured titles"),
                            ("show_continue_watching", "Continue Watching"),
                            ("show_saved_mixes", "Saved Mixes"),
                            ("show_recently_watched", "Recently Watched"),
                            ("show_recently_added", "Recently Added")):
            self._add_pref(home, name, title)

    def _add_pref(self, group, key, title):
        control = self.preferences[key] = Switch()
        group.row(title, control)
        control.toggled.connect(lambda on: self._preference(key, on))

    def _preference(self, key, value):
        h = self.host
        prefs = h._viewer_profile_current_preferences()
        prefs[key] = value
        h._home_state["profile_preferences"] = prefs
        h._home_state_save(force=True)
        if key.startswith("show_"):
            h._home_request_build()
        elif key in ("allow_background_video", "hero_auto_rotate"):
            h._viewer_apply_runtime_profile_preferences()

    def _build_themes(self, lay):
        self.browser = ThemeBrowser()
        self.browser.applyRequested.connect(self._apply_theme)
        self.browser.undoRequested.connect(self._undo_theme)
        lay.addWidget(self.browser)
        lay.addWidget(label("Themes change colors and glass. Your backgrounds, fonts and layout stay in place.", "muted"))

    def _apply_theme(self, name):
        h = self.host
        if name not in PRESETS or name == h._personalization["preset"]:
            return
        self.previous = {key: deepcopy(h._personalization[key]) for key in ("preset", "colors", "glass")}
        h._personalization = with_preset(h._personalization, h._personalization_default(name))
        self._commit_style()

    def _undo_theme(self):
        if self.previous is not None:
            self.host._personalization.update(self.previous)
            self.previous = None
            self._commit_style()

    def _commit_style(self):
        # The existing theme hook updates the live shell and persists the profile.
        from PySide6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.host._personalization_apply_current_theme(user_edit=True)
        finally:
            QApplication.restoreOverrideCursor()
        self.sync()

    def _build_playback(self, lay):
        h = self.host
        group = self.group(lay, "Episode markers")
        self.skips = {}
        for kind in ("intro", "outro"):
            control = self.skips[kind] = Switch()
            group.row("Skip " + kind + " automatically", control, "Only for episodes with a saved marker")
            control.toggled.connect(lambda on, k=kind: h._player_toggle_auto_skip(k, on))
        group = self.group(lay, "Subtitles")
        group.row("Subtitle style", button("Customize", h._player_open_subtitle_settings_dialog),
                  "Font, size, position and appearance")
        group = self.group(lay, "Quick access")
        for name, callback in (("Now Playing", h._nav_go_player), ("Movies", h._nav_go_movies),
                               ("TV Shows", h._nav_go_tv), ("My List", h._nav_go_my_list), ("Home", h._nav_go_home)):
            group.row(name, button("Open", callback))

    def _build_library(self, lay):
        h = self.host
        group = self.group(lay, "Your collection")
        h._settings_overview_values = {}
        for key, title in (("library", "Titles"), ("verified", "Verified"), ("sources", "Sources"),
                           ("momentum", "Watching"), ("profile", "Profile"), ("playback", "Startup")):
            value = label("", "muted")
            group.row(title, value)
            h._settings_overview_values[key] = value
        group = self.group(lay, "Manage")
        for name, action, callback in (
            ("Media library", "Edit titles", lambda: h._search_tabs.setCurrentWidget(h._search_media_library_tab)),
            ("Source folders", "Browse", h._nav_go_sources),
            ("Add a source folder", "Add folder", h._library_ui_add_source),
            ("Manage connections", "Manage", h._library_ui_manage_sources_dialog),
            ("Unresolved titles", "Review", h._library_hq_jump_to_discover),
            ("Poster artwork", "Edit artwork", h._ui_open_poster_art_dialog),
            ("Refresh from local files", "Refresh", lambda: h._home_catalog_start_async_refresh("settings-overview", allow_network=False)),
            ("Refresh with online metadata", "Refresh", lambda: h._home_catalog_start_async_refresh("settings-general", allow_network=True)),
        ):
            group.row(name, button(action, callback))
        diagnostics = self.group(lay, "Diagnostics")
        h._settings_overview_library_health = diagnostics.row("Library status", button("Check", h._library_run_health_check), "Checking…")
        h._settings_overview_library_diag_summary = diagnostics.row("Index", button("Repair", self._repair), "Index status")
        h._settings_overview_library_diag_status = diagnostics.row("Home catalog", button("Rebuild", lambda:
            h._library_rebuild_home_from_committed_catalog(reason="settings-diagnostics")), "Last scan")

    def _repair(self):
        if QMessageBox.question(self, "Repair library", "Repair the saved library index?") == QMessageBox.Yes:
            self.host._library_repair_index()

    def _build_about(self, lay):
        group = self.group(lay, "Omega " + self.version)
        group.row("Performance monitor", button("Open", self.host._perf_open_monitor))
        lay.addWidget(self.host._settings_build_changelog_panel(self))

    def _build_background(self, lay):
        group = self.group(lay, "Artwork")
        self.scope = combo([("global", "All pages"), ("home", "Home"), ("search", "Library & settings"), ("player", "Player")])
        group.row("Use on", self.scope, "Page artwork overrides the shared background.")
        self.scope.currentIndexChanged.connect(self._sync_background)
        self.file_notes = {}
        for kind, name in (("image", "Image"), ("video", "Video")):
            actions = QWidget()
            row = QHBoxLayout(actions)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(button("Choose", lambda k=kind: self._file(k)))
            row.addWidget(button("Clear", lambda k=kind: self._file(k, clear=True)))
            self.file_notes[kind] = group.row(name, actions, "None")
        fit = self.group(lay, "Display on all pages")
        self.fits = {}
        for (key, title), options in zip((("image_fit", "Image fit"), ("video_fit", "Video fit"),
                                          ("anchor", "Position")), self.background_choices):
            field = self.fits[key] = combo(options)
            fit.row(title, field)
            field.activated.connect(lambda _, k=key, c=field: self._change_fit(k, c.currentData()))
        glass = self.group(lay, "Color and glass")
        self.accent = button("Accent", self._accent)
        glass.row("Accent color", self.accent)
        self.glass = {}
        for key, title, limit in (("transparency", "Transparency", 100), ("blur_strength", "Blur", 48), ("radius", "Corner radius", 56)):
            slider = PassiveWheelSlider(Qt.Horizontal)
            slider.setRange(0, limit)
            slider.setTracking(False)
            slider.setFixedWidth(145)
            value = glass.row(title, slider, "0")
            slider.sliderMoved.connect(lambda v, note=value: note.setText(str(v)))
            slider.valueChanged.connect(lambda v, k=key: self._change_glass(k, v))
            self.glass[key] = slider, value

    def _media(self):
        bg = self.host._personalization["background"]
        scope = self.scope.currentData()
        return bg["global"] if scope == "global" else bg["pages"][scope]

    def _sync_background(self):
        cfg = self.host._personalization
        for kind, note in self.file_notes.items():
            path = self._media().get(kind, "")
            note.setText(Path(path).name if path else "None")
            note.setToolTip(path)
        for key, field in self.fits.items():
            choose(field, cfg["background"]["presentation"][key])
        for key, (slider, value) in self.glass.items():
            with QSignalBlocker(slider):
                slider.setValue(cfg["glass"][key])
            value.setText(str(slider.value()))
        color = QColor(cfg["colors"]["primary"]).name()
        self.accent.setText(color.upper())
        self.accent.setStyleSheet(f"background: {color}; color: {ink(color)};")

    def _file(self, kind, clear=False):
        filters = {"image": "Images (*.jpg *.jpeg *.png *.webp *.bmp)", "video": "Video (*.mp4 *.mkv *.webm *.mov *.avi)"}
        path = ""
        if not clear:
            path, _ = QFileDialog.getOpenFileName(self, "Choose background", str(Path.home()), filters[kind])
            if not path:
                return
        self._media()[kind] = path
        self._refresh_artwork()

    def _change_fit(self, key, value):
        self.host._personalization["background"]["presentation"][key] = value
        self._refresh_artwork()

    def _refresh_artwork(self):
        self.host._personalization_save(force=True)
        self.host._background_apply_for_current_page()
        self._sync_background()

    def _accent(self):
        colors = self.host._personalization["colors"]
        color = QColorDialog.getColor(QColor(colors["primary"]), self, "Accent color")
        if color.isValid():
            colors["primary"] = color.name()
            self.previous = None
            self._commit_style()

    def _change_glass(self, key, value):
        self.host._personalization["glass"][key] = value
        self.previous = None
        self.host._personalization_save(force=True)
        self.host._glass_apply_surface_chrome()
        self.sync()

    def _build_fonts(self, lay):
        from PySide6.QtGui import QFontDatabase
        group = self.group(lay, "Interface text")
        self.family = combo([(name, name) for name in QFontDatabase.families()])
        self.weight = combo([(v, str(v)) for v in range(300, 801, 100)])
        self.density = combo([(n, n) for n in ("Compact", "Balanced", "Cinematic", "Large")])
        self.scale = PassiveWheelSlider(Qt.Horizontal)
        self.scale.setRange(80, 130)
        self.scale.setFixedWidth(156)
        group.row("Font family", self.family)
        self.scale_note = group.row("Text size", self.scale, "100%")
        group.row("Weight", self.weight)
        group.row("Density preset", self.density)
        self.sample = label("Continue Watching\nThe northern coast   ·   Episode 4", "sample")
        lay.addWidget(self.sample)
        self.font_save = button("Apply typography", self._save_fonts, "primaryAction")
        row = QHBoxLayout()
        row.addWidget(self.font_save)
        row.addWidget(button("Reset", lambda: self._load_fonts(self.host._personalization_default()["typography"], True)))
        row.addStretch()
        lay.addLayout(row)
        self.font_dirty = False
        self.density.activated.connect(self._density_preset)
        for widget in (self.family, self.weight):
            widget.activated.connect(lambda: self._font_preview(True))
        self.scale.valueChanged.connect(lambda: self._font_preview(True))

    def _density_preset(self):
        scale, weight = {"Compact": (92, 500), "Balanced": (100, 500),
                         "Cinematic": (108, 600), "Large": (118, 500)}[self.density.currentText()]
        self.scale.setValue(scale)
        choose(self.weight, weight)
        self._font_preview(True)

    def _load_fonts(self, values, dirty=False):
        for key, widget in (("family", self.family), ("weight", self.weight), ("density", self.density)):
            if widget.findData(values[key]) < 0:
                widget.addItem(str(values[key]), values[key])
            choose(widget, values[key])
        with QSignalBlocker(self.scale):
            self.scale.setValue(values["scale"])
        self._font_preview(dirty)

    def _font_preview(self, dirty):
        self.font_dirty = dirty
        self.font_save.setEnabled(dirty)
        self.scale_note.setText(f"{self.scale.value()}%")
        font = QFont(self.family.currentText())
        font.setPixelSize(round(18 * self.scale.value()/100))
        font.setWeight(QFont.Weight(self.weight.currentData()))
        self.sample.setFont(font)
        self.sample.setStyleSheet(f"font-size: {font.pixelSize()}px; font-weight: {self.weight.currentData()};")

    def _save_fonts(self):
        self.host._personalization["typography"] = dict(family=self.family.currentText(), weight=self.weight.currentData(),
                                                         density=self.density.currentData(), scale=self.scale.value())
        self.font_dirty = False
        self._commit_style()

    def _build_intro(self, lay):
        group = self.group(lay, "Home animation")
        self.animation = Switch()
        self.once = Switch()
        self.motion = combo([(n,n) for n in ("Rail Cascade", "Cinematic Aperture", "Glass Console Boot",
                                            "Poster Constellation", "Command Sweep", "Minimal Fade", "No Animation")])
        self.duration = combo([(n,n) for n in ("Fast", "Balanced", "Cinematic")])
        group.row("Enable animation", self.animation)
        group.row("Style", self.motion)
        group.row("Speed", self.duration)
        group.row("Only once per launch", self.once)
        self.intro_save = button("Save", self._save_intro, "primaryAction")
        row = QHBoxLayout()
        row.addWidget(self.intro_save)
        row.addWidget(button("Preview", self._preview_intro))
        row.addWidget(button("Reset", lambda: self._load_intro(self.host._personalization_default()["intro_animation"], True)))
        row.addStretch()
        lay.addLayout(row)
        self.intro_dirty = False
        self.animation.toggled.connect(self._intro_changed)
        self.once.toggled.connect(self._intro_changed)
        self.motion.activated.connect(self._intro_changed)
        self.duration.activated.connect(self._intro_changed)
        self.motion_sample = label("Home", "sample")
        self.motion_sample.setMinimumHeight(118)
        self.motion_sample.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.motion_sample)
        lay.addWidget(label("Preview shows the fade timing used by Home.", "muted"))

    def _load_intro(self, values, dirty=False):
        choose(self.motion, values["style"])
        choose(self.duration, values["duration"])
        with QSignalBlocker(self.animation), QSignalBlocker(self.once):
            self.animation.setChecked(values["enabled"])
            self.once.setChecked(values["play_once"])
        self.intro_dirty = dirty
        self.intro_save.setEnabled(dirty)

    def _intro_changed(self):
        if self.sender() is self.motion:
            self.animation.setChecked(self.motion.currentText() != "No Animation")
        elif self.animation.isChecked() and self.motion.currentText() == "No Animation":
            self.motion.setCurrentIndex(0)
        self.intro_dirty = True
        self.intro_save.setEnabled(True)

    def _preview_intro(self):
        from PySide6.QtCore import QEasingCurve, QPropertyAnimation
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        if hasattr(self, "_fade"):
            self._fade.stop()
        effect = QGraphicsOpacityEffect(self.motion_sample)
        self.motion_sample.setGraphicsEffect(effect)
        self._fade = QPropertyAnimation(effect, b"opacity", effect)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._fade.setStartValue(0. if self.animation.isChecked() else 1.)
        self._fade.setEndValue(1.)
        duration = {"Fast": 420, "Balanced": 720, "Cinematic": 980}[self.duration.currentText()]
        self._fade.setDuration(min(520, duration) if self.motion.currentText() == "Minimal Fade" else duration)
        self._fade.start()

    def _save_intro(self):
        self.host._personalization["intro_animation"] = dict(enabled=self.animation.isChecked(), play_once=self.once.isChecked(),
                                                              style=self.motion.currentText(), duration=self.duration.currentText())
        self.host._personalization_save(force=True)
        self.intro_dirty = False
        self.intro_save.setEnabled(False)

    def _build_layout(self, lay):
        group = self.group(lay, "Layout preview")
        self.context = combo([("home", "Home"), ("player", "Player"), ("library", "Library"), ("settings", "Settings")])
        group.row("Page", self.context)
        self.preview = LayoutMap()
        self.preview.setMinimumHeight(350)
        lay.addWidget(self.preview)
        self.context.currentIndexChanged.connect(self._show_layout)
        self.reset_layout = button("Reset layout", self._reset_layout)
        self.apply_layout = button("Apply saved layout", lambda: self.host._layout_apply_context(self.context.currentData()), "primaryAction")
        row = QHBoxLayout()
        row.addWidget(self.apply_layout)
        row.addWidget(self.reset_layout)
        row.addStretch()
        lay.addLayout(row)
        self.layout_note = label("", "muted")
        lay.addWidget(self.layout_note)

    def _show_layout(self):
        key = self.context.currentData()
        self.host._layout_configure_preview(self.preview, key, self.context.currentText())
        self.preview.setMinimumHeight(425 if key == "settings" else 350)
        self.reset_layout.setVisible(key in ("player", "library"))
        self.apply_layout.setVisible(key != "settings")
        self.layout_note.setText({"settings": "Your previous panel layout is preserved. Settings now adapts to window width.",
                                  "home": "The Home preview shows the arrangement of the main sections."}.get(key, ""))

    def _reset_layout(self):
        if QMessageBox.question(self, "Reset layout", "Restore the default " + self.context.currentText() + " layout?") == QMessageBox.Yes:
            self.host._layout_reset_context(self.context.currentData())
            self._show_layout()


STYLE = """
QWidget#omegaPreferences { background:#0b101a; border-radius:18px; }
QWidget#omegaPreferences QWidget { background:transparent; color:#edf3fc; border:none; }
QWidget#omegaPreferences QFrame#sidebar { background:#111926; border-radius:16px; }
QWidget#omegaPreferences QLabel { font-size:13px; font-weight:400; padding:0; }
QWidget#omegaPreferences QLabel#navTitle { font-size:22px; font-weight:700; }
QWidget#omegaPreferences QLabel#pageTitle { font-size:26px; font-weight:700; }
QWidget#omegaPreferences QLabel#sectionTitle { font-size:16px; font-weight:600; }
QWidget#omegaPreferences QLabel#caption { color:#8b9cb6; font-size:10px; font-weight:600; letter-spacing:1px; }
QWidget#omegaPreferences QLabel#muted { color:#a8b7cd; font-size:12px; }
QWidget#omegaPreferences QLabel#rowName { font-size:14px; font-weight:500; }
QWidget#omegaPreferences QLabel#eyebrow { color:#a0e6e1; font-size:11px; font-weight:600; letter-spacing:1px; }
QWidget#omegaPreferences QLabel#feature { color:white; font-size:26px; font-weight:700; }
QWidget#omegaPreferences QFrame#group, QWidget#omegaPreferences QGroupBox,
QWidget#omegaPreferences QLabel#sample { background:#141e2d; border:1px solid #233145; border-radius:14px; }
QWidget#omegaPreferences QLabel#sample { padding:22px; }
QWidget#omegaPreferences QFrame#rule { background:#273245; }
QWidget#omegaPreferences QPushButton, QWidget#omegaPreferences QComboBox, QWidget#omegaPreferences QLineEdit {
 background:#202e43; color:#eff5fc; border:1px solid #35435a; border-radius:9px; padding:7px 13px;
 min-height:18px; min-width:0; font-size:13px; font-weight:500; }
QWidget#omegaPreferences QPushButton:hover { background:#2d405a; }
QWidget#omegaPreferences QPushButton#nav { text-align:left; background:transparent; border:none;
 color:#bdc9dc; padding:10px 12px; border-radius:9px; font-size:14px; }
QWidget#omegaPreferences QPushButton#nav:hover { background:#192639; }
QWidget#omegaPreferences QPushButton#nav:checked { background:#203b43; color:#92eee1; font-weight:600; }
QWidget#omegaPreferences QPushButton#primaryAction { background:#84e4d5; color:#082327; border:1px solid #84e4d5; font-weight:600; }
QWidget#omegaPreferences QPushButton#primaryAction:hover { background:#a7f3e8; }
QWidget#omegaPreferences QPushButton:disabled, QWidget#omegaPreferences QPushButton#primaryAction:disabled {
 background:#1a293c; color:#9faec4; border:1px solid #32455c; }
QWidget#omegaPreferences QLineEdit { background:#121c2a; selection-background-color:#336282; }
QWidget#omegaPreferences QComboBox { padding-right:25px; }
QWidget#omegaPreferences QComboBox::down-arrow { image:none; width:0; height:0; }
QWidget#omegaPreferences QComboBox::drop-down { width:22px; border:none; }
QWidget#omegaPreferences QComboBox QAbstractItemView { background:#152337; color:#edf3fc; selection-background-color:#2a4a61; }
QWidget#omegaPreferences QPushButton:focus, QWidget#omegaPreferences QPushButton#nav:focus,
QWidget#omegaPreferences QLineEdit:focus, QWidget#omegaPreferences QComboBox:focus { border:1px solid #86dbeb; }
QWidget#omegaPreferences QScrollBar:vertical { background:transparent; width:8px; margin:0; }
QWidget#omegaPreferences QScrollBar::handle:vertical { background:#394b62; border-radius:4px; min-height:30px; }
QWidget#omegaPreferences QScrollBar::add-line:vertical, QWidget#omegaPreferences QScrollBar::sub-line:vertical { height:0; }
QWidget#omegaPreferences QSlider::groove:horizontal { background:#3a485c; height:5px; border-radius:2px; }
QWidget#omegaPreferences QSlider::sub-page:horizontal { background:#84e4d5; border-radius:2px; }
QWidget#omegaPreferences QSlider::handle:horizontal { background:#d3fffa; width:16px; margin:-6px 0; border-radius:8px; }
"""
