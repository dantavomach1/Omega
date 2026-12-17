from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO.parent))
from omega.app import state_backup as backup
from omega.app.runtime_session import InstanceBusy, RESTORE_PENDING, data_root_lock, run_guarded
from omega.app.state_io import atomic_write_bytes


class StateBackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "state"
        self.original = {
            "Media/library.json": b'{"titles":[{"id":"fixture"}]}',
            "Media/.omega_cache/profiles.json": b'{"profiles":[{"id":"fixture","state":{"view":1}}]}',
            "Media/.omega_cache/profiles.json.last-good": b'{"profiles":[{"id":"fixture"}]}',
            "config/sources.json": b'{"sources":[]}',
            "Media/sources.txt": b'X:\\fixture-source',
            "Media/.omega_cache/library_backups/library.bak.20261216-123456.000abc.json": b'{"titles":[]}',
            "Media/.omega_cache/smart_shuffle_feedback.json": b'{"items":[]}',
        }
        for name, data in self.original.items():
            atomic_write_bytes(self.root / name, data)
        self.unmanaged = self.root / "Media" / "synthetic-unmanaged.bin"
        self.unmanaged.write_bytes(b"unmanaged")
        self.secret = self.root / "secrets" / "synthetic.env"
        self.secret.parent.mkdir()
        self.secret.write_text("fixture-not-a-real-secret")
        self.archive = self.base / "backup.zip"

    def create(self):
        return backup.make_backup(self.root, self.archive)

    def target(self):
        target = dict(self.original)
        target["Media/library.json"] = b'{"titles":[]}'
        target.pop("config/sources.json")
        target.pop("Media/.omega_cache/profiles.json.last-good")
        path = self.base / "target.zip"
        backup.publish_archive(path, target)
        return path, target

    def test_snapshot_exact_allowlist_and_no_overwrite(self):
        manifest = self.create()
        verified, data = backup.verify_archive(self.archive)
        self.assertEqual(manifest, verified)
        self.assertEqual(data, self.original)
        self.assertNotIn("secrets/synthetic.env", data)
        old = self.archive.read_bytes()
        with self.assertRaisesRegex(backup.BackupError, "new .zip"):
            self.create()
        self.assertEqual(self.archive.read_bytes(), old)

    def test_extra_zip_entry_and_path_traversal_rejected(self):
        self.create()
        with zipfile.ZipFile(self.archive, "a") as z:
            z.writestr("../outside.txt", b"fixture")
        with self.assertRaisesRegex(backup.BackupError, "membership"):
            backup.verify_archive(self.archive)
        self.assertFalse((self.base / "outside.txt").exists())

    def test_checksum_tamper_rejected_even_if_zip_crc_valid(self):
        self.create()
        with zipfile.ZipFile(self.archive) as z:
            files = {name: z.read(name) for name in z.namelist()}
        files["state/Media/library.json"] = b"x" * len(self.original["Media/library.json"])
        bad = self.base / "tampered.zip"
        with zipfile.ZipFile(bad, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        with self.assertRaisesRegex(backup.BackupError, "checksum"):
            backup.verify_archive(bad)
        self.assertEqual(backup.inventory(self.root), self.original)

    def test_case_collision_rejected(self):
        self.create()
        with zipfile.ZipFile(self.archive, "a") as z:
            z.writestr("STATE/Media/library.json", b"x")
        with self.assertRaisesRegex(backup.BackupError, "Duplicate"):
            backup.verify_archive(self.archive)

    def test_restore_requires_confirmation_and_preserves_exact_rollback(self):
        path, target = self.target()
        with self.assertRaisesRegex(backup.BackupError, "confirmation"):
            backup.restore_backup(self.root, path)
        self.assertEqual(backup.inventory(self.root), self.original)
        report = backup.restore_backup(self.root, path, confirmed=True)
        self.assertEqual(backup.inventory(self.root), target)
        self.assertEqual(backup.verify_archive(Path(report["rollback"]))[1], self.original)
        self.assertEqual(self.unmanaged.read_bytes(), b"unmanaged")
        self.assertTrue(self.secret.is_file())
        self.assertFalse(backup.pending_restore_path(self.root).exists())

    def test_malformed_state_is_archivable_but_not_restorable(self):
        atomic_write_bytes(self.root / "Media/library.json", b"{bad")
        self.create()
        self.assertEqual(backup.verify_archive(self.archive)[1]["Media/library.json"], b"{bad")
        with self.assertRaisesRegex(backup.BackupError, "invalid state"):
            backup.restore_backup(self.root, self.archive, confirmed=True)
        self.assertFalse(backup.pending_restore_path(self.root).exists())

    def test_lock_blocks_backup_and_restore(self):
        path, _ = self.target()
        with data_root_lock(self.root):
            with self.assertRaises(InstanceBusy):
                self.create()
            with self.assertRaises(InstanceBusy):
                backup.restore_backup(self.root, path, confirmed=True)
        self.assertFalse(self.archive.exists())

    def test_failed_apply_automatically_rolls_back(self):
        path, target = self.target()
        real_apply = backup.apply_state
        calls = []
        def inject_failure(root, files):
            calls.append(1)
            if len(calls) == 1:
                atomic_write_bytes(root / "Media/library.json", target["Media/library.json"])
                raise OSError("fixture write failure")
            return real_apply(root, files)
        with patch.object(backup, "apply_state", side_effect=inject_failure):
            with self.assertRaisesRegex(backup.BackupError, "original managed state was restored"):
                backup.restore_backup(self.root, path, confirmed=True)
        self.assertEqual(backup.inventory(self.root), self.original)
        self.assertFalse(backup.pending_restore_path(self.root).exists())

    def test_interrupted_transaction_blocks_launch_until_explicit_recovery(self):
        path, target = self.target()
        def interrupt(root, files):
            atomic_write_bytes(root / "Media/library.json", target["Media/library.json"])
            raise KeyboardInterrupt
        with patch.object(backup, "apply_state", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                backup.restore_backup(self.root, path, confirmed=True)
        self.assertTrue(backup.pending_restore_path(self.root).is_file())
        self.assertEqual(run_guarded(self.root, lambda: self.fail("launch ran"), lambda *args: None), RESTORE_PENDING)
        with self.assertRaisesRegex(backup.BackupError, "interrupted restore"):
            self.create()
        recovered = backup.recover_pending(self.root)
        self.assertTrue(recovered["recovered"])
        self.assertEqual(backup.inventory(self.root), self.original)
        self.assertFalse(backup.pending_restore_path(self.root).exists())

    def test_tampered_rollback_blocks_recovery_without_touching_state(self):
        path, target = self.target()
        def interrupt(root, files):
            atomic_write_bytes(root / "Media/library.json", target["Media/library.json"])
            raise KeyboardInterrupt
        with patch.object(backup, "apply_state", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                backup.restore_backup(self.root, path, confirmed=True)
        journal = json.loads(backup.pending_restore_path(self.root).read_text())
        rollback = self.root / "backups" / journal["rollback"]
        rollback.write_bytes(b"corrupt archive")
        before = backup.inventory(self.root)
        with self.assertRaises(backup.BackupError):
            backup.recover_pending(self.root)
        self.assertEqual(backup.inventory(self.root), before)
        self.assertTrue(backup.pending_restore_path(self.root).is_file())

    def test_managed_symlink_is_refused(self):
        src = self.root / "config/sources.json"
        target = self.base / "unrelated.json"
        target.write_bytes(b"untouchable")
        src.unlink()
        try:
            src.symlink_to(target)
        except OSError:
            self.skipTest("Local OS account cannot create symlinks")
        with self.assertRaisesRegex(backup.BackupError, "Link/junction"):
            self.create()
        self.assertEqual(target.read_bytes(), b"untouchable")

    def test_destination_in_live_media_refused(self):
        with self.assertRaisesRegex(backup.BackupError, "outside live"):
            backup.make_backup(self.root, self.root / "Media" / "backup.zip")


if __name__ == "__main__":
    unittest.main()
