"""Small durable-write primitive for local JSON state (no schema changes)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile


def atomic_write_bytes(target: Path, data: bytes) -> None:
    """Write, flush and replace on the same filesystem; never truncate the target."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.",
                                         suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def atomic_write_json(target: Path, payload: dict) -> None:
    atomic_write_bytes(target, json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"))
