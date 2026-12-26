import os
import unittest
from importlib.util import find_spec


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class PlayerKeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_activation_and_skips(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QWidget, QHBoxLayout, QPushButton
        from omega.player.player_chrome import configure_control_button
        win = QWidget()
        self.addCleanup(win.close)
        row = QHBoxLayout(win)
        buttons = [QPushButton() for _ in range(4)]
        for b in buttons:
            row.addWidget(b)
            for _ in range(2):
                configure_control_button(b, role="transport", text="Prev", min_w=54, tooltip="Previous")
        buttons[1].hide()
        buttons[2].setEnabled(False)
        win.show()
        win.activateWindow()
        self.app.processEvents()
        buttons[0].setFocus()
        QTest.keyClick(buttons[0], Qt.Key_Tab)
        self.assertIs(win.focusWidget(), buttons[-1])
        QTest.keyClick(buttons[-1], Qt.Key_Backtab, Qt.ShiftModifier)
        self.assertIs(win.focusWidget(), buttons[0])
        hits = []
        buttons[0].clicked.connect(lambda: hits.append(1))
        for count, key in enumerate((Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter), 1):
            QTest.keyClick(buttons[0], key)
            self.assertEqual(len(hits), count)

    def test_fullscreen_shortcuts(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from omega.player.fullscreen_window import FullscreenVideoWindow
        fs = FullscreenVideoWindow()
        self.addCleanup(fs.close)
        fs.show()
        fs._apply_chrome()
        hits = []
        fs.requestTogglePlayPause.connect(lambda: hits.append("play"))
        fs.requestExitFullscreen.connect(lambda: hits.append("exit"))
        QTest.keyClick(fs, Qt.Key_Space)
        QTest.keyClick(fs.playPauseBtn, Qt.Key_Space)
        QTest.keyClick(fs.fullBtn, Qt.Key_Return)
        QTest.keyClick(fs, Qt.Key_Escape)
        self.assertEqual(hits, ["play", "play", "exit", "exit"])
