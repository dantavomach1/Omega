# omega/paths.py
from __future__ import annotations

import os
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
FROZEN = bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))
RESOURCE_ROOT = Path(sys._MEIPASS).resolve() if FROZEN else PACKAGE_ROOT.parent

# Preserve the existing source-tree layout. Frozen releases use writable,
# per-user storage, never the executable's internal resources or the CWD.
if FROZEN:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    APP_ROOT = Path(local).expanduser().resolve() / "Omega"
else:
    APP_ROOT = PACKAGE_ROOT.parent

UI_PATH = RESOURCE_ROOT / "ui" / "main_v2.ui"
# A standalone repository clone may carry the UI inside its package.
if not FROZEN and not UI_PATH.is_file():
    package_ui = PACKAGE_ROOT / "ui" / "main_v2.ui"
    if package_ui.is_file():
        UI_PATH = package_ui

MEDIA_DIR = APP_ROOT / "Media"
SHOWS_DIR = MEDIA_DIR / "Shows"
CONFIG_DIR = APP_ROOT / "config"
SOURCES_PATH = CONFIG_DIR / "sources.json"
NATIVE_DIR = RESOURCE_ROOT / "native" if FROZEN else RESOURCE_ROOT

# Windows closes the directory when the returned handle is garbage collected.
_DLL_HANDLES = {}


def ensure_mpv_dll_on_path():
    root = str(NATIVE_DIR.resolve())
    parts = [
        entry.strip()
        for entry in os.environ.get("PATH", "").split(os.pathsep)
        if entry.strip() and entry.strip() not in (".", root)
    ]
    os.environ["PATH"] = os.pathsep.join([root, *parts])

    if hasattr(os, "add_dll_directory") and root not in _DLL_HANDLES:
        try:
            _DLL_HANDLES[root] = os.add_dll_directory(root)
        except OSError:
            # The existing backend reports an unavailable native library.
            pass
