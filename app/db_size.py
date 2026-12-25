import logging
import subprocess
import threading
import time
from pathlib import Path

from prometheus_client import CollectorRegistry, Gauge

from .metrics import BASE_LABELS

logger = logging.getLogger(__name__)


def db_size_bytes(path: Path) -> int:
    # An empty bind mount should never look like a tiny, healthy database.
    if not (path / "CURRENT").is_file():
        raise FileNotFoundError(f"Missing RocksDB CURRENT in {path}")
    result = subprocess.run(
        ["du", "-s", "-B1", "--", str(path)],
        check=True, capture_output=True, timeout=60,
    )
    return int(result.stdout.split(maxsplit=1)[0])


def start_db_monitor(path: str, registry: CollectorRegistry, labels: dict[str, str]) -> None:
    size = Gauge("ckb_db_size_bytes", "Allocated disk bytes in the CKB database directory",
                 BASE_LABELS, registry=registry)
    success = Gauge("ckb_db_scan_success", "Whether the last CKB DB scan succeeded",
                    BASE_LABELS, registry=registry)
    values = [labels[key] for key in BASE_LABELS]

    def monitor() -> None:
        while True:
            try:
                allocated = db_size_bytes(Path(path))
                size.labels(*values).set(allocated)
            except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
                logger.warning("CKB DB scan failed: %s", exc)
                size.remove(*values)
                success.labels(*values).set(0)
            else:
                success.labels(*values).set(1)
            time.sleep(300)

    threading.Thread(target=monitor, name="ckb-db-size", daemon=True).start()
