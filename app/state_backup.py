"""Offline, allowlisted local state snapshots and recoverable restore transactions."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid
import zipfile

from omega.app.runtime_session import data_root_lock, pending_restore_path
from omega.app.state_io import atomic_write_bytes, atomic_write_json

SCHEMA = 1
MAX_FILE = 128 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024
MAX_ENTRIES = 128
FIXED = frozenset({
    "config/sources.json", "Media/sources.txt", "Media/library.json",
    "Media/.omega_cache/home_state.json", "Media/.omega_cache/profiles.json",
    "Media/.omega_cache/profiles.json.last-good",
    "Media/.omega_cache/shuffle_state.json", "Media/.omega_cache/segment_skip_state.json",
    "Media/.omega_cache/smart_shuffle_user_history.json",
    "Media/.omega_cache/smart_shuffle_feedback.json",
    "Media/.omega_cache/smart_shuffle_learned_preferences.json",
    "Media/.omega_cache/smart_shuffle_profiles.json",
    "Media/.omega_cache/smart_shuffle_metadata.json",
    "Media/.omega_cache/metadata_cache.json", "Media/.omega_cache/catalog_enrichment.json",
})
BACKUP_PREFIX = "Media/.omega_cache/library_backups/"
BACKUP_NAME = re.compile(r"library\.bak\.[0-9][0-9a-f.-]{0,100}\.json")
ROLLBACK_NAME = re.compile(r"pre-restore-[0-9a-f]{32}\.zip")
MANIFEST = "manifest.json"


class BackupError(RuntimeError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def allowed(name: str) -> bool:
    return name in FIXED or (name.startswith(BACKUP_PREFIX) and
                            BACKUP_NAME.fullmatch(name[len(BACKUP_PREFIX):]) is not None)


def safe_path(root: Path, name: str) -> Path:
    """Reject links/junctions instead of following unexpected paths."""
    path = root
    for component in name.split("/"):
        if component in ("", ".", "..") or "\\" in component or ":" in component:
            raise BackupError("Unsafe state path")
        path = path / component
        if path.is_symlink() or path.is_junction():
            raise BackupError(f"Link/junction in managed path: {name}")
    return path


def managed_paths(root: Path) -> dict[str, Path]:
    present = {}
    names = set(FIXED)
    backups = safe_path(root, BACKUP_PREFIX.rstrip("/"))
    if backups.exists():
        if not backups.is_dir():
            raise BackupError("Library backup path is not a directory")
        names.update(BACKUP_PREFIX + file.name for file in backups.iterdir()
                     if BACKUP_NAME.fullmatch(file.name))
    for name in sorted(names):
        path = safe_path(root, name)
        if path.exists():
            if not path.is_file() or path.stat().st_nlink != 1:
                raise BackupError(f"Managed state is not an ordinary unlinked file: {name}")
            present[name] = path
    if len(present) > MAX_ENTRIES:
        raise BackupError("Too many managed state files")
    return present


def inventory(root: Path) -> dict[str, bytes]:
    result = {}
    total = 0
    for name, path in managed_paths(root).items():
        size = path.stat().st_size
        if size > MAX_FILE or total + size > MAX_TOTAL:
            raise BackupError("State exceeds this snapshot format's size limits")
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE + 1)
        if len(data) != size:
            raise BackupError(f"Managed file changed while reading: {name}")
        total += len(data)
        result[name] = data
    return result


def file_records(files: dict[str, bytes]) -> dict:
    return {name: {"bytes": len(data), "sha256": digest(data)}
            for name, data in sorted(files.items())}


def unique_json(data: bytes):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise BackupError("Duplicate JSON key")
            out[key] = value
        return out
    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs)


def verify_archive(archive: Path) -> tuple[dict, dict[str, bytes]]:
    """Read and hash each allowlisted entry; never extract arbitrary ZIP paths."""
    try:
        with zipfile.ZipFile(archive) as z:
            entries = z.infolist()
            if not entries or len(entries) > MAX_ENTRIES + 1:
                raise BackupError("Invalid archive entry count")
            names = [entry.filename for entry in entries]
            if len({name.casefold() for name in names}) != len(names) or MANIFEST not in names:
                raise BackupError("Duplicate archive names or missing manifest")
            if any(entry.is_dir() or entry.flag_bits & 1 or
                   entry.file_size > MAX_FILE or
                   ((entry.external_attr >> 16) & 0o170000) == 0o120000
                   for entry in entries):
                raise BackupError("Unsupported archive member")
            if sum(entry.file_size for entry in entries) > MAX_TOTAL + 1024 * 1024:
                raise BackupError("Archive exceeds unpacked size limit")
            if z.getinfo(MANIFEST).file_size > 1024 * 1024:
                raise BackupError("Oversize snapshot manifest")
            manifest = unique_json(z.read(MANIFEST))
            if (not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA or
                    manifest.get("kind") != "omega-local-state" or
                    not isinstance(manifest.get("files"), dict) or
                    not isinstance(manifest.get("snapshot_id"), str) or
                    not re.fullmatch(r"[0-9a-f]{32}", manifest["snapshot_id"])):
                raise BackupError("Unsupported snapshot manifest")
            records = manifest["files"]
            if len(records) > MAX_ENTRIES or not all(allowed(name) for name in records):
                raise BackupError("Snapshot lists an unmanaged file")
            if set(names) != {MANIFEST, *("state/" + name for name in records)}:
                raise BackupError("Archive membership differs from manifest")
            files = {}
            total = 0
            for name, record in sorted(records.items()):
                entry = z.getinfo("state/" + name)
                if (not isinstance(record, dict) or type(record.get("bytes")) is not int or
                        record["bytes"] != entry.file_size):
                    raise BackupError("Snapshot file size mismatch")
                data = z.read(entry)
                total += len(data)
                if total > MAX_TOTAL or record != {"bytes": len(data), "sha256": digest(data)}:
                    raise BackupError("Snapshot file checksum mismatch")
                files[name] = data
            return manifest, files
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile, RuntimeError) as exc:
        if isinstance(exc, BackupError):
            raise
        raise BackupError(f"Cannot verify snapshot: {type(exc).__name__}: {exc}") from exc


def publish_archive(archive: Path, files: dict[str, bytes], *, allow_empty: bool = False) -> dict:
    if archive.suffix.lower() != ".zip" or archive.exists() or archive.is_symlink():
        raise BackupError("Choose a new .zip file; existing backups are never overwritten")
    if not files and not allow_empty:
        raise BackupError("No managed Omega state exists yet")
    if (len(files) > MAX_ENTRIES or sum(map(len, files.values())) > MAX_TOTAL or
            any(not allowed(name) or len(data) > MAX_FILE for name, data in files.items())):
        raise BackupError("State exceeds the supported snapshot scope")
    manifest = {"schema": SCHEMA, "kind": "omega-local-state", "snapshot_id": uuid.uuid4().hex,
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "files": file_records(files)}
    archive.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    created = False
    try:
        with tempfile.NamedTemporaryFile(dir=archive.parent, prefix=".omega-backup-",
                                         suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                z.writestr(MANIFEST, json.dumps(manifest, indent=2, sort_keys=True))
                for name, data in sorted(files.items()):
                    z.writestr("state/" + name, data)
            stream.flush()
            os.fsync(stream.fileno())
        verified, _ = verify_archive(tmp)
        if verified != manifest:
            raise BackupError("Backup verification failed")
        # Exclusive publish, on NTFS or other supported local filesystems.
        with archive.open("xb") as dst:
            created = True
            with tmp.open("rb") as src:
                shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        if verify_archive(archive)[0] != manifest:
            raise BackupError("Published backup verification failed")
        return manifest
    except BaseException:
        if created:
            archive.unlink(missing_ok=True)
        raise
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def check_pending(root: Path) -> None:
    if pending_restore_path(root).exists():
        raise BackupError("An interrupted restore must be recovered before another state operation")


def make_backup(root: Path, archive: Path) -> dict:
    """Explicit local backup: no media, art files, logs, credentials or uploads."""
    with data_root_lock(root):
        check_pending(root)
        # Output cannot be any managed-state path; keep backup away from source folders.
        resolved = archive.resolve()
        if any(resolved.is_relative_to(root.resolve() / directory)
               for directory in ("Media", "config", "runtime", "logs")):
            raise BackupError("Choose a backup destination outside live state/media directories")
        return publish_archive(archive, inventory(root))


def validate_restore_content(files: dict[str, bytes]) -> None:
    """Integrity alone is not a schema proof. Reject obviously malformed state."""
    if not files:
        raise BackupError("Cannot restore an empty user snapshot")
    for name, data in files.items():
        if name == "Media/sources.txt":
            continue
        try:
            value = unique_json(data)
            if not isinstance(value, (dict, list)):
                raise BackupError("Expected a JSON object or array")
            if name == "Media/library.json" and not isinstance(value, dict):
                raise BackupError("Library must be a JSON object")
            if name.endswith(("profiles.json", "profiles.json.last-good")) and "/smart_shuffle_" not in name:
                if not isinstance(value, dict) or not isinstance(value.get("profiles"), list) or not value["profiles"]:
                    raise BackupError("Profile store is malformed")
        except (UnicodeError, ValueError, BackupError) as exc:
            raise BackupError(f"Snapshot has invalid state in {name}; recover/review before restoring") from exc


def apply_state(root: Path, files: dict[str, bytes]) -> None:
    """Caller owns lock and a verified pre-restore backup. Exact managed scope only."""
    current = managed_paths(root)
    for name, data in sorted(files.items()):
        if not allowed(name):
            raise BackupError("Refusing unmanaged state")
        atomic_write_bytes(safe_path(root, name), data)
    # Omitted files are explicitly absent in a complete snapshot; preserve their
    # original bytes in the rollback archive before removing them from live state.
    for name in sorted(set(current) - set(files)):
        safe_path(root, name).unlink()
    if file_records(inventory(root)) != file_records(files):
        raise BackupError("Restored state did not match snapshot exactly")


def rollback_path(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not ROLLBACK_NAME.fullmatch(name):
        raise BackupError("Invalid restore recovery reference")
    return safe_path(root, "backups/" + name)


def recover_owned(root: Path) -> dict:
    pending = pending_restore_path(root)
    if not pending.is_file():
        raise BackupError("No interrupted restore is recorded")
    journal = unique_json(pending.read_bytes())
    if not isinstance(journal, dict) or journal.get("schema") != SCHEMA:
        raise BackupError("Invalid restore journal; no state changed")
    rollback = rollback_path(root, journal.get("rollback"))
    manifest, files = verify_archive(rollback)
    if (manifest["snapshot_id"] != journal.get("rollback_id") or
            manifest["files"] != journal.get("rollback_files")):
        raise BackupError("Rollback archive no longer matches transaction record")
    apply_state(root, files)
    pending.unlink()
    return {"recovered": True, "rollback": str(rollback), "files": len(files)}


def recover_pending(root: Path) -> dict:
    with data_root_lock(root):
        return recover_owned(root)


def restore_backup(root: Path, archive: Path, *, confirmed: bool = False) -> dict:
    """Restore exact managed state under lock, preserving a verified rollback ZIP."""
    if not confirmed:
        raise BackupError("Explicit restore confirmation is required")
    manifest, files = verify_archive(archive)
    validate_restore_content(files)
    with data_root_lock(root):
        return restore_verified_owned(root, manifest, files)


def restore_verified_owned(root: Path, manifest: dict, files: dict[str, bytes]) -> dict:
    """Caller owns the lock; execute the shared verified restore transaction."""
    validate_restore_content(files)
    if manifest["files"] != file_records(files):
        raise BackupError("Restore input does not match its verified manifest")
    check_pending(root)
    rollback = rollback_path(root, "pre-restore-" + uuid.uuid4().hex + ".zip")
    previous = publish_archive(rollback, inventory(root), allow_empty=True)
    pending = pending_restore_path(root)
    transaction = {"schema": SCHEMA, "rollback": rollback.name,
                   "rollback_id": previous["snapshot_id"], "rollback_files": previous["files"],
                   "target_id": manifest["snapshot_id"]}
    atomic_write_json(pending, transaction)
    try:
        apply_state(root, files)
    except Exception as exc:
        try:
            recover_owned(root)
        except Exception as rollback_exc:
            raise BackupError(f"Restore interrupted; recovery is required: {rollback_exc}") from exc
        raise BackupError("Restore failed; original managed state was restored") from exc
    pending.unlink()
    return {"restored": True, "snapshot_id": manifest["snapshot_id"],
            "files": len(files), "rollback": str(rollback)}
