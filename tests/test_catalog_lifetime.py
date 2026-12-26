"""Exercise late catalog completions without indexing files or using the network."""
from importlib.util import find_spec
import os
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@unittest.skipUnless(find_spec("PySide6"), "Requires Qt for catalog signal tests")
class CatalogLifetimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from omega.library.ingestion_worker import CatalogRefreshRequest, CatalogRefreshTask

        request = CatalogRefreshRequest(
            refresh_id=7, reason="test", allow_network=False, max_network_lookups=0,
            cache_dir=Path("."), video_exts=(), image_exts=(), seed_groups=(),
            sources=(), movies_dir=Path("."), loose_episode_roots=(), worker_count=1,
        )
        self.shutdown = Event()
        self.task = CatalogRefreshTask(request, Event(), shutdown=self.shutdown)
        self.results = []
        self.task.signals.finished.connect(self.results.append)
        service = patch("omega.library.ingestion_worker.HomeCatalogService")
        self.build = service.start().return_value.build
        self.addCleanup(service.stop)

    def test_empty_catalog_settles_until_refresh_requested(self):
        from unittest.mock import Mock
        from omega.player.controller import PlayerController
        owner = Mock(_home_catalog_items=[], _home_catalog_refresh_inflight=False,
                     _home_catalog_needs_refresh=False)
        build = PlayerController._home_catalog_build_and_index
        self.assertEqual(build(owner), [])
        owner._home_catalog_start_async_refresh.assert_not_called()
        owner._home_catalog_needs_refresh = True
        self.assertEqual(build(owner), [])
        owner._home_catalog_start_async_refresh.assert_called_once_with("startup", allow_network=False)
        owner._home_catalog_refresh_inflight = True
        build(owner)
        owner._home_catalog_start_async_refresh.assert_called_once()

    def test_ordinary_cancellation_still_emits(self):
        from omega.library.home_catalog import CatalogBuildCancelled
        self.task.cancel_event.set()
        self.build.side_effect = CatalogBuildCancelled()
        self.task.run()
        self.assertTrue(self.results[0]["cancelled"])
        self.assertEqual(self.results[0]["refresh_id"], 7)

    def test_queued_task_does_not_start_after_exit(self):
        self.shutdown.set()
        self.task.run()
        self.build.assert_not_called()
        self.assertEqual(self.results, [])

    def test_shutdown_during_worker(self):
        from PySide6.QtCore import QThreadPool
        from omega.library.home_catalog import CatalogBuildCancelled
        started, cancelled = Event(), Event()

        def build(*args, should_cancel, **kwargs):
            started.set()
            if self.shutdown.wait(5) and should_cancel():
                cancelled.set()
            raise CatalogBuildCancelled()

        self.build.side_effect = build
        pool = QThreadPool()
        pool.start(self.task)
        self.assertTrue(started.wait(5))
        self.shutdown.set()
        self.assertTrue(pool.waitForDone(5000))
        self.app.processEvents()
        self.assertTrue(cancelled.is_set())
        self.assertEqual(self.results, [])

    def test_deleted_signal_object(self):
        from PySide6.QtCore import QEvent
        self.task.signals.deleteLater()
        self.app.sendPostedEvents(self.task.signals, QEvent.DeferredDelete)
        self.task.run()
        self.build.assert_called_once()
        self.assertEqual(self.results, [])
