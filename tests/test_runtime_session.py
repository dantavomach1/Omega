from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO.parent))
from omega.app import state_io
from omega.app.profiles import ProfileStore
from omega.app.runtime_session import ALREADY_RUNNING, data_root_lock, read_previous, run_guarded


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.journal = self.root / "runtime" / "session.json"
        self.notices = []

    def notify(self, title, detail):
        self.notices.append((title, detail))

    def state(self):
        return json.loads(self.journal.read_text(encoding="utf-8"))

    def test_clean_and_failed_session_keep_distinct_logs(self):
        self.assertEqual(run_guarded(self.root, lambda: None, self.notify), 0)
        first = self.state()
        self.assertEqual(first["status"], "clean")
        self.assertEqual(first["previous_status"], "first_launch")

        def fail():
            raise RuntimeError("synthetic launch failure")

        self.assertEqual(run_guarded(self.root, fail, self.notify), 1)
        second = self.state()
        self.assertEqual(second["status"], "failed")
        self.assertNotEqual(first["log"], second["log"])
        self.assertTrue((self.root / "logs" / first["log"]).is_file())
        self.assertIn("synthetic launch failure", (self.root / "logs" / second["log"]).read_text())
        self.assertEqual(run_guarded(self.root, lambda: 0, self.notify), 0)
        self.assertEqual(self.state()["previous_status"], "failed")
        self.assertTrue(any(title == "Omega recovery notice" for title, _ in self.notices))

    def test_duplicate_is_refused_and_cannot_change_journal(self):
        with data_root_lock(self.root):
            self.assertEqual(run_guarded(self.root, lambda: self.fail("launch ran"), self.notify), ALREADY_RUNNING)
            self.assertFalse(self.journal.exists())
            self.assertFalse((self.root / "logs").exists())

    def test_real_process_termination_releases_lock_and_preserves_evidence(self):
        code = """from pathlib import Path
import sys,time
from omega.app.runtime_session import run_guarded
root=Path(sys.argv[1])
def launch():
    (root / 'ready').write_text('ready')
    time.sleep(45)
    return 0
raise SystemExit(run_guarded(root,launch,lambda *args:None))
"""
        # Windows venv python.exe is a launcher. Waiting for that launcher after
        # kill() can race the separate interpreter that owns the file lock.
        interpreter = getattr(sys, "_base_executable", None) if os.name == "nt" else None
        proc = subprocess.Popen([interpreter or sys.executable, "-c", code, str(self.root)], cwd=REPO.parent)
        try:
            deadline = time.monotonic() + 10
            while not (self.root / "ready").exists():
                if proc.poll() is not None or time.monotonic() > deadline:
                    self.fail("Lock holder never became ready")
                time.sleep(0.02)
            active = self.journal.read_bytes()
            state = json.loads(active)
            self.assertEqual(state["pid"], proc.pid)
            self.assertEqual(state["status"], "active")
            self.assertEqual(run_guarded(self.root, lambda: self.fail("launch ran"), self.notify),
                             ALREADY_RUNNING)
            self.assertEqual(self.journal.read_bytes(), active)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
        self.assertEqual(run_guarded(self.root, lambda: 0, self.notify), 0)
        self.assertEqual(self.state()["previous_status"], "active")
        self.assertEqual(self.state()["previous_log"], state["log"])
        self.assertTrue((self.root / "logs" / state["log"]).is_file())

    def test_callback_error_in_clean_exit_is_classified(self):
        previous_hook = sys.excepthook
        def launch():
            try:
                raise ValueError("fixture callback")
            except ValueError:
                sys.excepthook(*sys.exc_info())
            return 0
        self.assertEqual(run_guarded(self.root, launch, self.notify), 0)
        self.assertEqual(self.state()["status"], "completed_with_errors")
        self.assertEqual(self.state()["callback_errors"], 1)
        self.assertIs(sys.excepthook, previous_hook)

    def test_corrupt_journal_and_path_traversal_are_not_trusted(self):
        self.journal.parent.mkdir()
        self.journal.write_text('{"schema":1,"status":"active","log":"../private"}')
        self.assertEqual(read_previous(self.journal), ("unknown", None))
        self.assertEqual(run_guarded(self.root, lambda: 0, self.notify), 0)
        self.assertEqual(self.state()["previous_status"], "unknown")

    def test_failed_atomic_replace_preserves_existing_bytes(self):
        target = self.root / "state.json"
        target.write_bytes(b"original")
        with patch.object(state_io.os, "replace", side_effect=OSError("simulated error")):
            with self.assertRaises(OSError):
                state_io.atomic_write_bytes(target, b"replacement")
        self.assertEqual(target.read_bytes(), b"original")
        self.assertEqual(list(self.root.iterdir()), [target])

    def test_profile_last_good_and_quarantine(self):
        path = self.root / "fixture-profile.json"
        store = ProfileStore(path, default_state_factory=lambda: {})
        store.load()
        store.active_state()["value"] = "last_good"
        store.save()
        original = path.read_bytes()
        store.active_state()["value"] = "new_value"
        store.save()
        backup = path.with_name(path.name + ".last-good")
        self.assertEqual(backup.read_bytes(), original)
        corrupt = b'{"truncated"'
        path.write_bytes(corrupt)
        recovered = ProfileStore(path, default_state_factory=lambda: {})
        recovered.load()
        self.assertEqual(recovered.active_state()["value"], "last_good")
        recovered.save()
        self.assertEqual(backup.read_bytes(), original)
        quarantined = list(self.root.glob(path.name + ".corrupt-*"))
        self.assertEqual(len(quarantined), 1)
        self.assertEqual(quarantined[0].read_bytes(), corrupt)
        self.assertEqual(json.loads(path.read_text())["profiles"][0]["state"]["value"], "last_good")


if __name__ == "__main__":
    unittest.main()
