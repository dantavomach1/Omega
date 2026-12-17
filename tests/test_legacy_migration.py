from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO.parent))
from omega.app import legacy_migration as migration
from omega.app import state_backup as backup
from omega.app.runtime_session import InstanceBusy, data_root_lock
from omega.app.state_io import atomic_write_bytes
from omega.library.migrate import migrate_sources_txt_to_library_json


class LegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.source = self.base / "old"
        self.target = self.base / "new"
        for name in ("Shows", "Movies"):
            (self.source / "Media" / name).mkdir(parents=True)
        external = self.base / "external"
        external.mkdir()
        self.disabled = {"path": str(external), "enabled": False, "label": "disabled", "source_id": "stable"}
        self.original = {
            migration.LIBRARY: json.dumps({"version": 2, "sources": [self.disabled], "titles": [{"title_id": "fixture"}]}).encode(),
            migration.LEGACY: str(external).encode(),
            migration.CONFIG: json.dumps({"sources": [str(external)]}).encode(),
            "Media/.omega_cache/profiles.json": b'{"profiles":[{"id":"synthetic"}]}',
        }
        self.prior = {"Media/library.json": b'{"titles":[]}', "Media/.omega_cache/home_state.json": b'{}'}
        for root, files in ((self.source, self.original), (self.target, self.prior)):
            for name, data in files.items():
                atomic_write_bytes(root / name, data)
        self.media = self.source / "Media/Movies/synthetic.bin"
        self.media.write_bytes(b"unmanaged")

    def test_preview_is_read_only_and_import_rolls_back(self):
        before = sorted(p.relative_to(self.source) for p in self.source.rglob("*"))
        target_before = sorted(p.relative_to(self.target) for p in self.target.rglob("*"))
        plan = migration.preview(self.source, self.target)
        self.assertEqual(before, sorted(p.relative_to(self.source) for p in self.source.rglob("*")))
        self.assertEqual(target_before, sorted(p.relative_to(self.target) for p in self.target.rglob("*")))
        self.assertEqual(len(plan.added_sources), 2)
        self.assertEqual(plan.removed, ("Media/.omega_cache/home_state.json",))
        result = migration.import_project(plan, confirmed=True)
        self.assertEqual(backup.inventory(self.source), self.original)
        self.assertEqual(before, sorted(p.relative_to(self.source) for p in self.source.rglob("*")))
        self.assertEqual(self.media.read_bytes(), b"unmanaged")
        self.assertEqual(backup.verify_archive(Path(result["source_snapshot"]))[1], self.original)
        self.assertEqual(backup.verify_archive(Path(result["rollback"]))[1], self.prior)
        expected = backup.verify_archive(Path(result["import_snapshot"]))[1]
        self.assertEqual(backup.inventory(self.target), expected)
        lib = json.loads(expected[migration.LIBRARY])
        self.assertEqual(lib["sources"][0], self.disabled)
        self.assertEqual(lib["titles"], [{"title_id": "fixture"}])
        self.assertEqual({x["path"] for x in lib["sources"][1:]}, set(plan.added_sources))
        migrate_sources_txt_to_library_json(self.target / migration.LEGACY, self.target / migration.LIBRARY)
        self.assertEqual(backup.inventory(self.target), expected)
        backup.restore_backup(self.target, Path(result["rollback"]), confirmed=True)
        self.assertEqual(backup.inventory(self.target), self.prior)

    def test_confirmation_overlap_and_changed_source(self):
        plan = migration.preview(self.source, self.target)
        with self.assertRaisesRegex(backup.BackupError, "confirmation"):
            migration.import_project(plan)
        for destination in (self.source, self.source / "new", self.source.parent):
            with self.assertRaisesRegex(backup.BackupError, "non-overlapping"):
                migration.preview(self.source, destination)
        (self.source / migration.LIBRARY).write_bytes(b'{"titles":[]}')
        with self.assertRaisesRegex(backup.BackupError, "changed since preview"):
            migration.import_project(plan, confirmed=True)
        self.assertEqual(backup.inventory(self.target), self.prior)

    def test_changed_target_and_shared_lock(self):
        plan = migration.preview(self.source, self.target)
        with data_root_lock(self.target), self.assertRaises(InstanceBusy):
            migration.import_project(plan, confirmed=True)
        (self.target / migration.LIBRARY).write_bytes(b'{"titles":[{"id":"new"}]}')
        with self.assertRaisesRegex(backup.BackupError, "changed since preview"):
            migration.import_project(plan, confirmed=True)
        self.assertFalse((self.target / "backups").exists())

    def test_relative_or_malformed_source_rejected(self):
        (self.source / migration.LIBRARY).write_bytes(b'{"sources":["relative"]}')
        with self.assertRaisesRegex(backup.BackupError, "relative"):
            migration.preview(self.source, self.target)
        (self.source / migration.LIBRARY).write_bytes(b'{"sources":17}')
        with self.assertRaisesRegex(backup.BackupError, "source list"):
            migration.preview(self.source, self.target)

    def test_config_only_legacy_import(self):
        (self.source / migration.LIBRARY).unlink()
        (self.source / migration.LEGACY).unlink()
        plan = migration.preview(self.source, self.target)
        migration.import_project(plan, confirmed=True)
        lib = json.loads((self.target / migration.LIBRARY).read_bytes())
        self.assertEqual(lib["sources"][0], self.disabled["path"])
        self.assertEqual(len(lib["sources"]), 3)

    def test_pending_restore_and_unrecognizable_project_rejected(self):
        pending = self.target / "runtime/restore-pending.json"
        atomic_write_bytes(pending, b'{}')
        with self.assertRaisesRegex(backup.BackupError, "interrupted restore"):
            migration.preview(self.source, self.target)
        pending.unlink()
        for name in (migration.LIBRARY, migration.CONFIG, migration.LEGACY):
            (self.source / name).unlink()
        with self.assertRaisesRegex(backup.BackupError, "recognizable"):
            migration.preview(self.source, self.target)

    def test_legacy_merge_keeps_structured_records_when_new_path_added(self):
        extra = self.base / "extra"
        extra.mkdir()
        (self.source / migration.LEGACY).write_text(str(extra), encoding="utf-8")
        migrate_sources_txt_to_library_json(self.source / migration.LEGACY, self.source / migration.LIBRARY)
        records = json.loads((self.source / migration.LIBRARY).read_bytes())["sources"]
        self.assertEqual(records, [self.disabled, str(extra)])

    def test_apply_failure_uses_shared_rollback(self):
        plan = migration.preview(self.source, self.target)
        original_apply = backup.apply_state
        def fail_once(root, files):
            if files != self.prior:
                atomic_write_bytes(root / migration.LIBRARY, b'{"partial":true}')
                raise OSError("synthetic failure")
            original_apply(root, files)
        with patch.object(backup, "apply_state", side_effect=fail_once):
            with self.assertRaisesRegex(backup.BackupError, "original managed state was restored"):
                migration.import_project(plan, confirmed=True)
        self.assertEqual(backup.inventory(self.target), self.prior)
        self.assertEqual(backup.inventory(self.source), self.original)


if __name__ == "__main__":
    unittest.main()
