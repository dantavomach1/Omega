"""Read-only preset browsing. Only the explicit Apply action crosses into saved state."""
from __future__ import annotations

from copy import deepcopy
from math import ceil, sin
from random import Random

from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QSize
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from omega.ui.customization_studio import FocusSafeComboBox
from omega.ui.theme_catalog import OMEGA_THEME_PRESETS as PRESETS, THEME_CATEGORIES


def with_preset(current, defaults):
    """Apply the visual style only. Keep user media, layout and playback settings."""
    updated = deepcopy(current)
    for key in ("preset", "colors", "glass"):
        updated[key] = deepcopy(defaults[key])
    return updated


def mix(a, b, ratio):
    left, right = QColor(a), QColor(b)
    return QColor(*(round(x + (y - x) * ratio) for x, y in
                    zip(left.getRgb()[:3], right.getRgb()[:3])))


def ink(color):
    rgb = [v / 255 for v in QColor(color).getRgb()[:3]]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    luminance = sum(x * y for x, y in zip(linear, (.2126, .7152, .0722)))
    return "#0a1020" if luminance > .19 else "#ffffff"


def paint_palette(p, rect, name, colors):
    """A small procedural lake scene functions as a five-color palette sample."""
    p.save()
    p.translate(rect.topLeft())
    w, h = rect.width(), rect.height()
    p.setClipRect(QRectF(0, 0, w, h), Qt.IntersectClip)
    rng = Random(name)
    base, primary, secondary = (QColor(colors[k]) for k in ("background", "primary", "secondary"))
    night = mix(base, "#060b1c", .46)
    sun = mix(secondary, "#fffbec", .58)
    horizon = h * .71
    sx, sy = w * rng.uniform(.63, .81), h * rng.uniform(.28, .43)
    gradient = QLinearGradient(0, 0, 0, horizon)
    for stop, col in ((0, mix(night, primary, .23)), (.62, primary), (1, secondary)):
        gradient.setColorAt(stop, col)
    p.fillRect(QRectF(0, 0, w, h), gradient)
    glow = QRadialGradient(QPointF(sx, sy), h * .86)
    glow.setColorAt(0, sun)
    glow.setColorAt(.32, mix(sun, primary, .26))
    glow.setColorAt(1, Qt.transparent)
    p.fillRect(QRectF(0, 0, w, h), glow)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 145))
    for _ in range(int(w / 9)):
        r = rng.uniform(.3, .95)
        p.drawEllipse(QPointF(rng.random() * w, rng.random() * sy), r, r)
    p.setBrush(sun)
    p.drawEllipse(QPointF(sx, sy), .119 * h, .119 * h)
    for layer in range(5):
        ridge = QPainterPath(QPointF(0, horizon))
        phase = rng.uniform(0, 6)
        drift = 0
        for x in range(0, int(w) + 3, 2):
            t = x / w
            drift = drift * .87 + rng.uniform(-.012, .012)
            valley = .17 * (1 - min(1, abs(t - sx / w) * 4))
            y = .37 + layer * .068 + .085 * sin(t * 10 + phase) + .046 * sin(t * 26 + phase)
            ridge.lineTo(x, h * (y + valley + drift))
        ridge.lineTo(w, horizon)
        ridge.closeSubpath()
        p.fillPath(ridge, mix(mix(primary, sun, .32), night, .2 + layer * .19))
    lake = QLinearGradient(0, horizon, 0, h)
    lake.setColorAt(0, mix(primary, secondary, .36))
    lake.setColorAt(.14, mix(primary, night, .38))
    lake.setColorAt(1, night)
    p.fillRect(QRectF(0, horizon, w, h - horizon), lake)
    for _ in range(int(w * .65)):
        y = rng.random()
        x = rng.uniform(0, w)
        light = abs(x - sx) < h * (.07 + y * .2)
        color = QColor(sun if light else secondary)
        color.setAlpha(int((160 if light else 48) * (1 - y)))
        p.fillRect(QRectF(x, horizon + y * .29 * h, rng.uniform(2, 22), .85), color)
    p.restore()


class Panorama(QFrame):
    """Cached at the actual device pixel ratio for high-DPI displays."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._key = None
        self.set_palette("Aurora", PRESETS["Aurora"]["colors"])

    def set_palette(self, name, colors):
        self.name, self.colors = name, dict(colors)
        self.update()

    def paintEvent(self, event):
        dpr = self.devicePixelRatioF()
        key = (self.size(), dpr, self.name, self.colors)
        if key != self._key:
            pix = QPixmap(self.size() * dpr)
            pix.setDevicePixelRatio(dpr)
            pix.fill(Qt.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.Antialiasing)
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()), 16, 16)
            p.setClipPath(path)
            paint_palette(p, QRectF(self.rect()), self.name, self.colors)
            shade = QLinearGradient(0, 0, self.width(), 0)
            shade.setColorAt(0, QColor(6, 11, 23, 253))
            shade.setColorAt(.3, QColor(6, 11, 23, 213))
            shade.setColorAt(.76, QColor(6, 11, 23, 0))
            p.fillRect(self.rect(), shade)
            if getattr(self, "sample", False) and self.width() >= 560:
                self._sample(p)
            p.end()
            self._key, self._pix = key, pix
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._pix)
        painter.end()


    def _sample(self, p):
        # Contrast and surface sample for the selected preset, including custom colors.
        c = self.colors
        p.translate(self.width()-205, (self.height()-110)/2)
        p.setPen(QPen(QColor(c["border"]), 1))
        color = QColor(c["card"])
        if "transparent" in PRESETS.get(self.name, {}).get("category", ""):
            color.setAlpha(218)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(0, 0, 184, 110), 12, 12)
        font = QFont(self.font())
        font.setPixelSize(15)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        p.setPen(QColor(c["text"]))
        p.drawText(15, 27, "Continue watching")
        font.setPixelSize(12)
        font.setWeight(QFont.Normal)
        p.setFont(font)
        p.setPen(QColor(c["muted_text"]))
        p.drawText(15, 48, "Episode 4   ·   38 min")
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["border"]))
        p.drawRoundedRect(QRectF(15, 57, 154, 3), 1.5, 1.5)
        p.setBrush(QColor(c["secondary"]))
        p.drawRoundedRect(QRectF(15, 57, 92, 3), 1.5, 1.5)
        p.setBrush(QColor(c["primary"]))
        p.drawRoundedRect(QRectF(15, 71, 82, 26), 7, 7)
        p.setPen(QColor(ink(c["primary"])))
        p.drawText(QRectF(15, 71, 82, 26), Qt.AlignCenter, "Resume")


class SectionChoice(FocusSafeComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#c5d6e6"), 1.6))
        x, y = self.width() - 17, self.height() // 2
        painter.drawLine(x-4, y-2, x, y+2)
        painter.drawLine(x, y+2, x+4, y-2)
        painter.end()


class ThemeTile(QAbstractButton):
    def __init__(self, name, parent):
        super().__init__(parent)
        self.name, self.active = name, False
        self.setAccessibleName(name)
        self.setToolTip(name + " · " + PRESETS[name]["description"])
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCheckable(True)
        self.setFixedHeight(116)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(170, 116)

    def minimumSizeHint(self):
        return QSize(100, 116)

    def paintEvent(self, event):
        c = PRESETS[self.name]["colors"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        p.setClipPath(path)
        p.fillPath(path, QColor(c["card"]))
        paint_palette(p, QRectF(2, 2, rect.width(), 66), self.name, c)
        p.setPen(Qt.NoPen)
        for i, key in enumerate(("primary", "secondary", "background")):
            p.setBrush(QColor(c[key]))
            p.drawEllipse(QPointF(17 + 12*i, 55), 5., 5.)
        if self.active:
            p.setBrush(QColor("#101928"))
            p.drawRoundedRect(QRectF(rect.right()-62, 10, 54, 22), 11, 11)
            p.setPen(Qt.white)
            f = QFont(self.font())
            f.setPixelSize(11)
            p.setFont(f)
            p.drawText(QRectF(rect.right()-62, 10, 54, 22), Qt.AlignCenter, "Active")
        f = QFont(self.font())
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(ink(c["card"])))
        name = p.fontMetrics().elidedText(self.name, Qt.ElideRight, self.width()-24)
        p.drawText(13, 87, name)
        f.setPixelSize(11)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.drawText(13, 104, THEME_CATEGORIES[PRESETS[self.name]["category"]])
        p.setClipping(False)
        outline = "#ffffff" if self.hasFocus() else "#76e1da" if self.isChecked() else "#a3b4cc" if self.underMouse() else "#354156"
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(outline), 2.5 if self.isChecked() or self.hasFocus() else 1))
        p.drawPath(path)
        p.end()


class ThemeBrowser(QWidget):
    applyRequested = Signal(str)
    undoRequested = Signal()

    def __init__(self):
        super().__init__()
        self.active = self.selected = ""
        self.page = 0
        self.columns = 0
        self.cards = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.scene = Panorama()
        self.scene.setMinimumHeight(168)
        self.scene.sample = True
        layout.addWidget(self.scene)
        banner = QVBoxLayout(self.scene)
        banner.setContentsMargins(22, 17, 22, 17)
        banner.setSpacing(6)
        self.status = QLabel()
        self.status.setObjectName("eyebrow")
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setObjectName("feature")
        self.title.setWordWrap(True)
        banner.addWidget(self.status)
        banner.addWidget(self.title)
        buttons = QHBoxLayout()
        self.apply = QPushButton("Apply theme")
        self.apply.setObjectName("primaryAction")
        self.apply.clicked.connect(lambda: self.applyRequested.emit(self.selected))
        self.undo = QPushButton("Undo")
        self.undo.setToolTip("Restore the previous palette and glass settings")
        self.undo.clicked.connect(lambda: self.undoRequested.emit())
        buttons.addWidget(self.apply)
        buttons.addWidget(self.undo)
        buttons.addStretch()
        banner.addSpacing(6)
        banner.addLayout(buttons)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search themes")
        self.search.setAccessibleName("Search themes")
        self.search.setClearButtonEnabled(True)
        self.category = SectionChoice()
        self.category.setFixedWidth(148)
        self.category.setAccessibleName("Theme type")
        self.category.addItem("All styles", "")
        for key, name in THEME_CATEGORIES.items():
            self.category.addItem(name, key)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.category)
        layout.addLayout(filters)
        self.grid = QGridLayout()
        self.grid.setSpacing(10)
        layout.addLayout(self.grid)
        self.empty = QPushButton("No matches · Clear filters")
        self.empty.clicked.connect(self.clear_filters)
        layout.addWidget(self.empty)
        pagination = QHBoxLayout()
        self.count = QLabel()
        self.count.setObjectName("muted")
        pagination.addWidget(self.count, 1)
        self.back = QPushButton("Previous")
        self.forward = QPushButton("Next")
        self.back.clicked.connect(lambda: self.move_page(-1))
        self.forward.clicked.connect(lambda: self.move_page(1))
        pagination.addWidget(self.back)
        pagination.addWidget(self.forward)
        layout.addLayout(pagination)
        self.search.textChanged.connect(self.filter)
        self.category.currentIndexChanged.connect(self.filter)
        self.filter()

    def clear_filters(self):
        self.category.setCurrentIndex(0)
        self.search.clear()
        self.search.setFocus()

    def filter(self):
        query = self.search.text().strip().casefold()
        style = self.category.currentData()
        featured = ("Aurora", "Gilded Noir", "Rose Theater", "Slate Neon", "Velvet Midnight",
                    "Ivory Afterglow", "Midnight OLED", "Cinema Ember", "Viridian Frame", "Monarch")
        order = {name: i for i, name in enumerate(featured)}
        ordered = sorted(PRESETS.items(), key=lambda item: (order.get(item[0], len(order)), item[0]))
        self.matches = [n for n, preset in ordered
                        if (not style or style == preset["category"])
                        and query in (n + " " + preset["description"] + " " +
                                      THEME_CATEGORIES[preset["category"]]).casefold()]
        self.page = 0
        self.populate()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cols = max(1, min(5, (self.width()+10)//188))
        if cols != self.columns:
            self.columns = cols
            self.populate()

    def move_page(self, delta):
        self.page += delta
        self.populate()

    def populate(self):
        cols = self.columns or 3
        size = cols * 2
        total = len(self.matches)
        self.page = min(max(0, self.page), max(0, ceil(total / size)-1))
        start = self.page * size
        for card in self.cards.values():
            self.grid.removeWidget(card)
            card.hide()
        for col in range(5):
            self.grid.setColumnStretch(col, int(col < cols))
        for index, name in enumerate(self.matches[start:start+size]):
            if name not in self.cards:
                card = self.cards[name] = ThemeTile(name, self)
                card.clicked.connect(lambda checked=False, n=name: self.select(n))
            card = self.cards[name]
            self.grid.addWidget(card, index//cols, index%cols)
            card.show()
        end = min(total, start + size)
        self.count.setText(f"{start+1}–{end} of {total}" if total else "0 themes")
        self.empty.setVisible(not total)
        self.back.setEnabled(start > 0)
        self.forward.setEnabled(end < total)
        self._mark()

    def sync(self, config, undo=False, *, reset=False):
        active = config.get("preset", "Aurora")
        self.active_colors = config.get("colors", {})
        changed = active != self.active
        self.active = active
        self.undo.setVisible(undo)
        if reset or changed or not self.selected:
            self.select(active)
        else:
            self.select(self.selected)

    def select(self, name):
        self.selected = name
        active = name == self.active
        preset = PRESETS.get(name, PRESETS["Aurora"])
        colors = dict(preset["colors"])
        if active:
            colors.update(self.active_colors)
        self.scene.set_palette(name, colors)
        self.title.setText(name)
        self.title.setMaximumWidth(305)
        self.status.setText("CURRENT THEME" if active else "PREVIEW    /    " + THEME_CATEGORIES[preset["category"]].upper())
        self.apply.setEnabled(not active)
        accent = QColor(colors["primary"]).name()
        self.apply.setStyleSheet(f"QPushButton:enabled {{ background:{accent}; border-color:{accent}; color:{ink(accent)}; }}")
        self.apply.setText("In use" if active else "Apply theme")
        self._mark()

    def _mark(self):
        for name, card in self.cards.items():
            card.active = self.active == name
            card.setChecked(self.selected == name)
            card.setAccessibleDescription("Active theme" if card.active else "Preview theme")
            card.update()
