# omega/ui_loader.py
import hashlib
import json
import re

from PySide6.QtCore import QDir, QFile, QResource
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import QMainWindow

from omega.paths import FROZEN, RESOURCE_ROOT, UI_PATH


_registered_count = None


def register_frozen_resources() -> int:
    """Register sealed, compiled Qt resources before QUiLoader reads the UI."""
    global _registered_count
    if not FROZEN:
        # Preserve the existing source launch; only the frozen builder emits
        # a binary resource manifest.
        return 0
    if _registered_count is not None:
        return _registered_count
    folder = RESOURCE_ROOT / "qt-resources"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("schema") != 1 or
            not isinstance(manifest.get("archives"), list)):
        raise RuntimeError("Invalid bundled Qt resource manifest")
    seen = set()
    registered = []
    try:
        for archive in manifest["archives"]:
            name, digest, resources = archive["name"], archive["sha256"], archive["resources"]
            if (not isinstance(name, str) or not re.fullmatch(r"resource-[0-9]{3,}\.rcc", name) or
                    not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest) or
                    not isinstance(resources, dict) or not resources):
                raise RuntimeError("Invalid bundled Qt resource record")
            path = folder / name
            if path.is_symlink() or path.is_junction():
                raise RuntimeError("Untrusted Qt resource path")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise RuntimeError("Bundled Qt resource checksum mismatch")
            for virtual, expected in resources.items():
                if (not isinstance(virtual, str) or not virtual.startswith(":/") or
                        virtual.casefold() in seen or QFile.exists(virtual) or
                        not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected)):
                    raise RuntimeError("Invalid or colliding bundled Qt resource name")
                seen.add(virtual.casefold())
            if not QResource.registerResource(str(path)):
                raise RuntimeError(f"Qt could not register {name}")
            registered.append(path)
            for virtual, expected in resources.items():
                file = QFile(virtual)
                if not file.open(QFile.ReadOnly):
                    raise RuntimeError(f"Qt resource unavailable: {virtual}")
                try:
                    actual = hashlib.sha256(bytes(file.readAll())).hexdigest()
                finally:
                    file.close()
                if actual != expected:
                    raise RuntimeError(f"Qt resource bytes do not match reviewed image: {virtual}")
    except Exception:
        for path in reversed(registered):
            QResource.unregisterResource(str(path))
        raise
    _registered_count = len(seen)
    return _registered_count


def load_main_window() -> QMainWindow:
    print(f"[DEBUG] Looking for UI at: {UI_PATH}")
    if not UI_PATH.exists():
        raise FileNotFoundError(f"UI not found: {UI_PATH}")

    register_frozen_resources()
    f = QFile(str(UI_PATH))
    if not f.open(QFile.ReadOnly):
        raise RuntimeError(f"Could not open UI file: {UI_PATH}")

    loader = QUiLoader()
    loader.setWorkingDirectory(QDir(str(UI_PATH.parent)))
    try:
        win = loader.load(f)
    finally:
        f.close()

    if win is None:
        raise RuntimeError("QUiLoader failed to load the UI (win is None).")

    print("[DEBUG] UI loaded successfully")
    print("[DEBUG] Root widget:", type(win), "objectName:", win.objectName())
    win.resize(1200, 800)
    return win
