"""Non-distributable Windows packaging experiment with a pinned libmpv runtime."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen

from build_windows import build, MPV_NAMES

# Exact upstream release asset and digest independently checked against GitHub's
# release metadata. No third-party executable is published by this probe.
RUNTIME_URL = ("https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/"
               "20261210/mpv-dev-x86_64-20261210-git-afd386480c.7z")
RUNTIME_SHA256 = "9f7cb0c52e4e1297aa5ab2e33fe59273b81646a8d93b9361042d8d4c875d3af5"
RUNTIME_BYTES = 32156873

FIXTURE_UI = """<?xml version="1.0" encoding="UTF-8"?>
<ui version="4.0">
 <class>OmegaPackagingProbe</class>
 <widget class="QMainWindow" name="OmegaPackagingProbe">
  <widget class="QWidget" name="centralwidget">
   <layout class="QVBoxLayout" name="layout">
    <item><widget class="QPushButton" name="navHomeBtn"><property name="text"><string>TEST</string></property><property name="icon"><iconset resource="../fixture.qrc"><normaloff>:/omega-probe/icon.bmp</normaloff></iconset></property></widget></item>
    <item><widget class="QPushButton" name="navSearchBtn"/></item>
    <item><widget class="QPushButton" name="navPlayerBtn"/></item>
    <item><widget class="QStackedWidget" name="pages">
     <widget class="QWidget" name="homePage">
      <layout class="QVBoxLayout" name="probeHomeLayout">
       <item><widget class="QScrollArea" name="homeScrollArea">
        <property name="widgetResizable"><bool>true</bool></property>
        <widget class="QWidget" name="homeScrollContents">
         <layout class="QVBoxLayout" name="probeHomeScrollLayout">
          <item><widget class="QWidget" name="homeContent"/></item>
         </layout>
        </widget>
       </widget></item>
      </layout>
     </widget>
     <widget class="QWidget" name="playerPage">
      <layout class="QVBoxLayout" name="probePlayerLayout">
       <item><widget class="QFrame" name="videoFrame">
        <layout class="QVBoxLayout" name="probeVideoLayout">
         <item><widget class="QWidget" name="videoHost"/></item>
        </layout>
       </widget></item>
       <item><widget class="QWidget" name="playerControlsBar">
        <layout class="QHBoxLayout" name="probeControlsLayout">
         <item><widget class="QPushButton" name="playerPlayPauseBtn"/></item>
         <item><widget class="QPushButton" name="playerStopBtn"/></item>
        </layout>
       </widget></item>
      </layout>
     </widget>
     <widget class="QWidget" name="searchPage"/>
    </widget></item>
   </layout>
  </widget>
 </widget>
 <resources><include location="../fixture.qrc"/></resources>
 <connections/>
</ui>
"""


def fetch_pinned_runtime(directory: Path) -> Path:
    archive = directory / "upstream-runtime.7z"
    with urlopen(RUNTIME_URL, timeout=120) as response, archive.open("xb") as output:
        if urlsplit(response.geturl()).scheme != "https":
            raise RuntimeError("Insecure runtime download redirect")
        digest = hashlib.sha256()
        size = 0
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > RUNTIME_BYTES:
                raise RuntimeError("Runtime download exceeds pinned length")
            output.write(chunk)
            digest.update(chunk)
    if size != RUNTIME_BYTES or digest.hexdigest() != RUNTIME_SHA256:
        raise RuntimeError("Pinned runtime download length/hash mismatch")
    extractor = shutil.which("7z") or str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "7-Zip" / "7z.exe")
    if not Path(extractor).is_file():
        raise RuntimeError("7-Zip executable not installed")
    extracted = directory / "extract"
    extracted.mkdir()
    # The exact archive is hash-pinned. Flat extraction of DLLs only; no scripts
    # or headers from the upstream archive are run.
    subprocess.run([extractor, "e", "-y", f"-o{extracted}", str(archive), "*.dll", "-r"],
                   check=True, timeout=120)
    matches = [p for p in extracted.iterdir() if p.is_file() and p.name.lower() in MPV_NAMES]
    if len(matches) != 1:
        raise RuntimeError("Expected one libmpv DLL in pinned archive")
    return extracted


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = args.report.resolve()
    if report.exists():
        raise RuntimeError("Choose a fresh evidence path")
    with tempfile.TemporaryDirectory(prefix="omega-probe-") as work:
        root = Path(work).resolve()
        ui = root / "ui" / "main_v2.ui"
        ui.parent.mkdir()
        ui.write_text(FIXTURE_UI, encoding="utf-8")
        # Create a tiny original synthetic 8x8 24-bit BMP for the resource
        # compiler and actual QUiLoader icon rendering. No user artwork.
        import struct
        pixels = bytes([32, 128, 240]) * 64
        bitmap = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
        bitmap += struct.pack("<IiiHHIIiiII", 40, 8, 8, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
        (root / "fixture-icon.bmp").write_bytes(bitmap + pixels)
        (root / "fixture.qrc").write_text(
            '<RCC><qresource prefix="/omega-probe"><file alias="icon.bmp">fixture-icon.bmp</file></qresource></RCC>',
            encoding="utf-8")
        native = fetch_pinned_runtime(root)
        build(ui, native, report, fixture=True)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["upstream_runtime"] = {"url": RUNTIME_URL, "archive_sha256": RUNTIME_SHA256, "bytes": RUNTIME_BYTES}
    report.write_text(json.dumps(data, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
