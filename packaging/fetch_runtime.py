"""Fetch an owner-approved, checksum-pinned flat native-runtime ZIP for CI."""
from __future__ import annotations

import argparse
import hashlib
import shutil
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen
import zipfile

MAX_BYTES = 600 * 1024 * 1024


def fetch(url: str, expected: str, dest: Path) -> None:
    if urlsplit(url).scheme != "https" or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("Require HTTPS URL and exact SHA-256")
    if urlsplit(url).username is not None or urlsplit(url).password is not None:
        raise ValueError("Do not embed credentials in runtime URLs")
    if dest.exists():
        raise ValueError("Destination must not already exist")
    with tempfile.TemporaryDirectory(prefix="omega-native-") as tmp:
        archive = Path(tmp) / "native.zip"
        digest = hashlib.sha256()
        size = 0
        with urlopen(url, timeout=60) as response, archive.open("wb") as out:
            if urlsplit(response.geturl()).scheme != "https":
                raise ValueError("Insecure redirect")
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("Runtime ZIP exceeds size limit")
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != expected.lower():
            raise ValueError("Runtime ZIP checksum mismatch")
        with zipfile.ZipFile(archive) as z:
            entries = z.infolist()
            if not entries or len(entries) > 150 or sum(i.file_size for i in entries) > MAX_BYTES:
                raise ValueError("Unexpected runtime ZIP size")
            seen = set()
            for info in entries:
                name = info.filename
                lower = name.lower()
                if (not re.fullmatch(r"[A-Za-z0-9_. -]+", name)
                    or name in {".", ".."} or lower in seen or info.is_dir()
                    or not (lower.endswith(".dll") or lower == "ffmpeg.exe"
                            or (lower.startswith(("license", "copying", "notice"))
                                and Path(lower).suffix in {".txt", ".md", ""}))):
                    raise ValueError(f"Unexpected or unsafe runtime ZIP entry: {name!r}")
                seen.add(lower)
            dest.mkdir(parents=True)
            for info in entries:
                with z.open(info) as src, (dest / info.filename).open("xb") as out:
                    shutil.copyfileobj(src, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("sha256")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    fetch(args.url, args.sha256, args.destination)
