"""Create an owner-review ZIP of the original Designer UI and explicit images only."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from build_windows import ui_inputs

MAX_UI_BYTES = 150 * 1024 * 1024


def collect(ui: Path, output: Path) -> dict:
    """Never archive a whole project, parent tree, media folders or user state."""
    if output.suffix.lower() != ".zip" or output.exists():
        raise ValueError("Choose a new ZIP path for the owner-reviewed UI package")
    inputs = ui_inputs(ui)
    forbidden = {"media", "movies", "shows", "videos", "downloads", ".omega_cache",
                 "thumbnails", "logs", "secrets", "cache", "config", "build", "dist"}
    files = []
    total = 0
    for target, source in sorted(inputs.items()):
        source_rel = source.relative_to(ui.parent.parent.resolve())
        if any(part.casefold() in forbidden for part in (*target.parts, *source_rel.parts)):
            raise ValueError(f"Private/runtime asset location is not eligible: {target.as_posix()}")
        size = source.stat().st_size
        total += size
        if total > MAX_UI_BYTES:
            raise ValueError("UI bundle exceeds 150 MiB; review source images manually")
        data = source.read_bytes()
        if len(data) != size:
            raise ValueError(f"Input changed while collecting: {target.as_posix()}")
        files.append((target.as_posix(), data))
    manifest = {
        "purpose": "owner_review_only_original_ui",
        "status": "UI contract checked; not a runtime or executable",
        "files": [{"path": target, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                  for target, data in files],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="omega-ui-export-", dir=output.parent) as tmp:
        archive = Path(tmp) / "review.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for target, data in files:
                z.writestr(target, data)
            z.writestr("ui-input-manifest.json", json.dumps(manifest, indent=2))
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None or set(z.namelist()) != {target for target, _ in files} | {"ui-input-manifest.json"}:
                raise RuntimeError("UI archive verification failed")
            for target, data in files:
                if z.read(target) != data:
                    raise RuntimeError(f"UI archive content mismatch: {target}")
        with archive.open("rb") as source, output.open("xb") as dest:
            shutil.copyfileobj(source, dest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ui", type=Path, required=True, help="Exact original main_v2.ui file")
    parser.add_argument("--output", type=Path, required=True, help="New local ZIP; never uploads")
    args = parser.parse_args()
    result = collect(args.ui, args.output)
    print(f"Owner review required: {args.output}\n{len(result['files'])} explicitly referenced files; no automatic upload.")
