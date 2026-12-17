"""Standalone native data maintenance window, independent of Omega's original UI."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from omega.app.state_backup import make_backup, recover_pending, restore_backup, verify_archive
from omega.app.runtime_session import pending_restore_path


class MaintenanceWindow(QWidget):
    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        self.setWindowTitle("Omega · Data Maintenance")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        intro = QLabel("Protect or restore Omega's library records, profiles and settings. "
                       "Close the main application first. Media files and external artwork are not copied.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        for label, handler in (
            ("Create verified backup…", self.backup),
            ("Verify an existing backup…", self.verify),
            ("Restore managed settings and library…", self.restore),
            ("Recover interrupted restore", self.recover),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            layout.addWidget(button)
            if handler == self.recover:
                self.recover_button = button
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.refresh_status()

    def refresh_status(self):
        pending = pending_restore_path(self.root).exists()
        self.recover_button.setEnabled(pending)
        self.status.setText("Interrupted restore detected. Recover before starting Omega."
                            if pending else "No interrupted restore is recorded.")

    def task(self, func):
        try:
            text = func()
            QMessageBox.information(self, "Omega Data Maintenance", text)
        except Exception as exc:
            QMessageBox.critical(self, "Omega maintenance failed", str(exc))
        self.refresh_status()

    def backup(self):
        chosen, _ = QFileDialog.getSaveFileName(self, "Save private local backup",
                                               str(Path.home() / "Omega-backup.zip"), "Omega backup (*.zip)")
        if chosen:
            def operation():
                report = make_backup(self.root, Path(chosen))
                return f"Verified backup of {len(report['files'])} managed files.\n{chosen}\n\nKeep this private; it is not encrypted."
            self.task(operation)

    def choose_archive(self):
        selected, _ = QFileDialog.getOpenFileName(self, "Select Omega backup", str(Path.home()),
                                                "Omega backup (*.zip)")
        return Path(selected) if selected else None

    def verify(self):
        archive = self.choose_archive()
        if archive:
            def operation():
                manifest, _ = verify_archive(archive)
                return f"Archive integrity verified: {len(manifest['files'])} managed files.\nThis is not a compatibility or signature check."
            self.task(operation)

    def restore(self):
        archive = self.choose_archive()
        if archive and QMessageBox.question(
            self, "Confirm replacement of managed state",
            "Restore replaces the managed library records, profiles and settings with the snapshot. "
            "Files absent from the snapshot will be removed from managed state. A private verified rollback ZIP "
            "will be saved first. Movies, shows and external artwork will not be changed. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            def operation():
                report = restore_backup(self.root, archive, confirmed=True)
                return f"Restored {report['files']} managed files.\nPrevious data: {report['rollback']}"
            self.task(operation)

    def recover(self):
        if QMessageBox.question(
            self, "Confirm interrupted restore recovery",
            "Restore the exact pre-restore managed state from the verified rollback ZIP?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            self.task(lambda: f"Recovered {recover_pending(self.root)['files']} managed files.")


def run_maintenance(root: Path) -> int:
    app = QApplication([])
    from omega.theme import apply_dark_palette
    apply_dark_palette(app)
    window = MaintenanceWindow(root)
    window.show()
    return app.exec()
