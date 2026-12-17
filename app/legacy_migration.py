"""Preview and import managed state from an existing Omega project, locally only."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import uuid

from omega.app import state_backup as backup
from omega.app.runtime_session import data_root_lock

LIBRARY = "Media/library.json"
CONFIG = "config/sources.json"
LEGACY = "Media/sources.txt"


@dataclass(frozen=True)
class MigrationPlan:
    source: Path
    target: Path
    original: tuple
    existing: tuple
    imported: tuple
    added_sources: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def removed(self) -> tuple[str, ...]:
        return tuple(sorted({row[0] for row in self.existing} -
                            {row[0] for row in self.imported}))


def signature(files: dict[str, bytes]) -> tuple:
    return tuple((name, record["bytes"], record["sha256"])
                 for name, record in backup.file_records(files).items())


def roots(source: Path, target: Path) -> tuple[Path, Path]:
    for root in (source, target):
        if root.is_symlink() or root.is_junction():
            raise backup.BackupError("Select actual project and data directories, not links/junctions")
    source, target = source.resolve(), target.resolve()
    if source.is_relative_to(target) or target.is_relative_to(source):
        raise backup.BackupError("The original project and destination must be separate, non-overlapping folders")
    if not source.is_dir() or not backup.safe_path(source, "Media").is_dir():
        raise backup.BackupError("Select the old project data root containing the Media folder")
    # Never follow redirected runtime/backups paths when creating our transaction.
    for name in ("runtime", "backups", "runtime/instance.lock", "runtime/restore-pending.json"):
        backup.safe_path(target, name)
    backup.safe_path(source, "runtime/restore-pending.json")
    backup.check_pending(source)
    backup.check_pending(target)
    return source, target


def source_list(value: object) -> list:
    if isinstance(value, dict):
        value = value.get("sources", [])
    if not isinstance(value, list):
        raise backup.BackupError("Unsupported source list; review the original settings")
    return value


def source_key(path: str) -> str:
    # Lexical identity only, so preview never probes external media/network shares.
    return os.path.normpath(path).rstrip("\\/").casefold()


def transform(source: Path, files: dict[str, bytes]) -> tuple[dict[str, bytes], tuple[str, ...], tuple[str, ...]]:
    backup.validate_restore_content(files)
    if not any(name in files for name in (LIBRARY, CONFIG, LEGACY)):
        raise backup.BackupError("No recognizable library or source settings in this project")
    library = backup.unique_json(files[LIBRARY]) if LIBRARY in files else {"version": 2, "titles": []}
    records = list(source_list(library.get("sources", []))) if LIBRARY in files else (
        list(source_list(backup.unique_json(files[CONFIG]))) if CONFIG in files else [])
    warnings = ["Close the old Omega before importing; older versions do not share the new app lock.",
                "Only managed records are imported. Media and artwork remain at their original locations.",
                "External drives, embedded title/art paths, and actual playback are not verified."]
    seen = {}
    def checked(record):
        path = record if isinstance(record, str) else record.get("path") if isinstance(record, dict) else None
        if not isinstance(path, str) or not path.strip() or not Path(path).is_absolute():
            raise backup.BackupError("Blank, relative or unsupported source path; correct it in the old project before importing")
        return path
    for record in records:
        path = checked(record)
        key = source_key(path)
        if key in seen:
            raise backup.BackupError("Duplicate source paths in the library; review before importing")
        seen[key] = record
    # The config mirror may still be consumed by compatibility tools; do not
    # reinterpret relative paths there after the application root changes.
    if CONFIG in files:
        for record in source_list(backup.unique_json(files[CONFIG])):
            checked(record)
    added = []
    def add(path: str, why: str):
        key = source_key(path)
        if key in seen:
            existing = seen[key]
            if isinstance(existing, dict) and not existing.get("enabled", True):
                warnings.append(f"Existing disabled source stays disabled: {path}")
            return
        record = {"path": path, "enabled": True, "label": why}
        records.append(record)
        seen[key] = record
        added.append(path)
    if LEGACY in files:
        try:
            raw = files[LEGACY].decode("utf-8-sig")
        except UnicodeError as exc:
            raise backup.BackupError("Legacy source list is not UTF-8; review before importing") from exc
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if len(line) >= 2 and line[0] == line[-1] and line[0] in "\"'":
                line = line[1:-1].strip()
            add(checked(line), "Legacy source list")
    # These paths were implicit in the old controller. Make them explicit for
    # the new data root, without scanning or relocating any media.
    for name in ("Shows", "Movies"):
        folder = backup.safe_path(source, f"Media/{name}")
        if folder.is_dir():
            add(str(folder), f"Original Omega {name}")
    imported = dict(files)
    if added or LIBRARY not in files:
        library["sources"] = records
        imported[LIBRARY] = json.dumps(library, indent=2, ensure_ascii=False).encode("utf-8")
    backup.validate_restore_content(imported)
    return imported, tuple(added), tuple(warnings)


def capture(source: Path, target: Path) -> tuple[MigrationPlan, dict, dict]:
    source, target = roots(source, target)
    original = backup.inventory(source)
    imported, added, warnings = transform(source, original)
    current = backup.inventory(target)
    if signature(backup.inventory(source)) != signature(original):
        raise backup.BackupError("Original state changed during inspection; close the old Omega and retry")
    return MigrationPlan(source, target, signature(original), signature(current),
                         signature(imported), added, warnings), original, imported


def preview(source: Path, target: Path) -> MigrationPlan:
    return capture(source, target)[0]


def import_project(plan: MigrationPlan, *, confirmed: bool = False) -> dict:
    if not confirmed:
        raise backup.BackupError("Explicit import confirmation required")
    source, target = roots(plan.source, plan.target)
    with data_root_lock(target):
        refreshed, original, imported = capture(source, target)
        if refreshed != plan:
            raise backup.BackupError("Source or destination changed since preview; review a fresh preview")
        prefix = uuid.uuid4().hex
        raw_archive = backup.safe_path(target, f"backups/legacy-original-{prefix}.zip")
        import_archive = backup.safe_path(target, f"backups/legacy-import-{prefix}.zip")
        backup.publish_archive(raw_archive, original)
        backup.publish_archive(import_archive, imported)
        manifest, verified = backup.verify_archive(import_archive)
        # Last check before any live managed state is replaced. Non-cooperating
        # legacy writers still cannot be locked without changing the old tree.
        if signature(backup.inventory(source)) != plan.original or signature(backup.inventory(target)) != plan.existing:
            raise backup.BackupError("State changed during import preparation; no live state replaced")
        result = backup.restore_verified_owned(target, manifest, verified)
        return {**result, "source_snapshot": str(raw_archive), "import_snapshot": str(import_archive)}
