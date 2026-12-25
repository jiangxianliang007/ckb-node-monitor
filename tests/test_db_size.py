import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from prometheus_client import CollectorRegistry

from app.config import load_config
from app.db_size import db_size_bytes, start_db_monitor
from app.main import create_app
from app.metrics import BASE_LABELS


class DBSizeTest(unittest.TestCase):
    @patch.dict(os.environ, CKB_NODE_RPC_URL="http://localhost:8114", CHAIN="testnet",
                NODE_NAME="test-1", CKB_DB_PATH=" ")
    def test_disabled(self):
        with patch("app.main.start_db_monitor") as start:
            app = create_app(load_config())
            start.assert_not_called()
        with patch("app.main.MetricsCollector.collect"):
            response = app.test_client().get("/metrics")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(b"ckb_db_", response.data)

    def test_disk_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "data db"
            db.mkdir()
            with self.assertRaises(FileNotFoundError):
                db_size_bytes(db)
            (db / "CURRENT").write_text("MANIFEST-1")
            (db / "block.sst").write_bytes(b"x" * 8192)
            (db / "link").hardlink_to(db / "block.sst")
            expected = sum(p.stat().st_blocks * 512 for p in
                           (db, db / "CURRENT", db / "block.sst"))
            self.assertEqual(db_size_bytes(db), expected)

    def test_failure_and_recovery(self):
        registry = CollectorRegistry()
        labels = dict.fromkeys(BASE_LABELS, "sample")
        samples = []

        def capture(_):
            samples.append(tuple(registry.get_sample_value(name, labels)
                                 for name in ("ckb_db_size_bytes", "ckb_db_scan_success")))
            if len(samples) == 4:
                raise StopIteration

        scans = [FileNotFoundError(), 100, subprocess.TimeoutExpired("du", 60), 200]
        with patch("app.db_size.threading.Thread") as thread, \
                patch("app.db_size.db_size_bytes", side_effect=scans), \
                patch("app.db_size.time.sleep", side_effect=capture):
            start_db_monitor("/db", registry, labels)
            with self.assertRaises(StopIteration):
                thread.call_args.kwargs["target"]()
        self.assertEqual(samples, [(None, 0), (100, 1), (None, 0), (200, 1)])
