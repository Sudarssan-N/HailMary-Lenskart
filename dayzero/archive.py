"""One active sales archive. Publish only after the worker and both readbacks succeed."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Lock, Thread, Timer
from time import time

from dayzero.finance import Finance

MAX_ARCHIVE = 256 * 1024 * 1024
PART_SIZE = 2 * 1024 * 1024
PART_TTL = 3600
DAY_ONE = "2027-01-01"
ROOT = Path(__file__).resolve().parents[1]


def storage(root=ROOT):
    return Path(os.environ.get("DAYZERO_DATA", root / "output")).resolve()


def active_folder(home):
    marker = home / "active-orders.json"
    if not marker.is_file():
        return None
    digest = json.loads(marker.read_text())["digest"]
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Invalid active archive")
    folder = home / ("lenskart-" + digest[:12])
    if json.loads((folder / "summary.json").read_text())["archive_sha256"] != digest:
        raise ValueError("Saved sales source does not match its archive")
    return folder


def build(archive, folder, progress=lambda message: None):
    # Keep an existing final snapshot and its reviewer file when adding day one.
    if (folder / DAY_ONE / "summary.json").is_file():
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".build-") as tmp:
        target = Path(tmp) / "publish"
        cmd = [
            sys.executable,
            "-B",
            str(ROOT / "order_close/run.py"),
            str(archive),
            "--output",
            str(target),
        ]
        # Do not pass proxy credentials or cloud configuration to the ZIP parser.
        env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR", "HOME") if k in os.environ}
        with subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env
        ) as worker:
            for line in worker.stdout:
                progress(line.strip())
            if worker.wait():
                raise ValueError("Source checks failed. Use the complete Lenskart sales pack.")
        if not folder.exists():
            target.rename(folder)
        else:
            if (
                json.loads((target / "summary.json").read_text())["archive_sha256"]
                != json.loads((folder / "summary.json").read_text())["archive_sha256"]
            ):
                raise ValueError("Archive identity mismatch")
            (target / DAY_ONE).rename(folder / DAY_ONE)


class SalesBook:
    """Pair every evidence date with an isolated review list."""

    def __init__(self, orders):
        self.views = {}
        if not orders:
            return
        self.add("", orders)
        folder = orders.path.parent / DAY_ONE
        if folder.is_dir():
            from dayzero.orders import Orders

            first = Orders(folder)
            if (
                first.summary["snapshot"] != DAY_ONE
                or first.summary["archive_sha256"] != orders.summary["archive_sha256"]
            ):
                raise ValueError("Day-one snapshot mismatch")
            self.add(DAY_ONE, first)
        marker = orders.path.parent.parent / "active-orders.json"
        if marker.is_file():
            self.describe(json.loads(marker.read_text()))

    def describe(self, source):
        for orders, _ in self.views.values():
            if source.get("digest") == orders.summary["archive_sha256"] and source.get("name"):
                orders.summary["archive"] = source["name"]

    def add(self, key, orders):
        ledger = Finance(orders.path.parent, orders)
        orders.summary["review_head"] = ledger.head
        self.views[key] = (orders, ledger)


class Imports:
    def __init__(self, home, orders):
        self.home = home
        self.book = SalesBook(orders)
        self.status = {"state": "idle"}
        self.busy = Lock()
        self.writing = Lock()
        self.partial = home / ".incoming"
        self.manifest = self.partial / "transfer.json"
        self.expiry = None
        if self.manifest.is_file():
            self.status = json.loads(self.manifest.read_text())
            self._schedule_cleanup()

    def _schedule_cleanup(self):
        if self.expiry:
            self.expiry.cancel()
        delay = max(0, self.manifest.stat().st_mtime + PART_TTL - time())
        self.expiry = Timer(delay, self._expire)
        self.expiry.daemon = True
        self.expiry.start()

    def _expire(self):
        with self.writing:
            if self.manifest.exists() and time() - self.manifest.stat().st_mtime >= PART_TTL:
                shutil.rmtree(self.partial)
                if self.status["state"] == "partial":
                    self.status = {"state": "idle"}

    def receive_part(self, stream, size, name, digest, index, total):
        """Save only complete parts. A retry may arrive out of order or twice."""
        start = index * PART_SIZE
        if (
            not re.fullmatch("[a-f0-9]{64}", digest)
            or not 0 <= start < total <= MAX_ARCHIVE
            or size != min(PART_SIZE, total - start)
        ):
            raise ValueError("Invalid ZIP part.")
        block = stream.read(size)
        if len(block) != size:
            raise OSError("Incomplete part")
        with self.writing:
            if self.status.get("digest") == digest and self.status["state"] in {
                "processing",
                "ready",
            }:
                return self.status
            if not self.busy.acquire(blocking=False):
                raise ValueError("An archive is already being imported.")
            started = False
            try:
                self.partial.mkdir(mode=0o700, parents=True, exist_ok=True)
                archive = self.partial / "sales.zip"
                if shutil.disk_usage(self.home).free < 5 * 1024**3:
                    raise ValueError("The server needs 5 GiB of free space for this import.")
                parts = set()
                if self.manifest.exists():
                    prior = json.loads(self.manifest.read_text())
                    if prior["digest"] == digest and prior["total"] == total and archive.exists():
                        parts.update(prior["parts"])
                    elif index != 0:
                        raise ValueError("A different archive is being imported.")
                if not parts:
                    self.manifest.unlink(missing_ok=True)
                    archive.unlink(missing_ok=True)
                with archive.open("r+b" if parts else "xb") as f:
                    f.seek(start)
                    f.write(block)
                parts.add(index)
                if len(parts) * PART_SIZE < total:
                    state = {
                        "state": "partial",
                        "digest": digest,
                        "name": name,
                        "parts": sorted(parts),
                        "total": total,
                    }
                    temp = self.partial / "next.json"
                    temp.write_text(json.dumps(state))
                    temp.replace(self.manifest)
                    self.status = state
                    self._schedule_cleanup()
                    return state
                tmp = tempfile.TemporaryDirectory(dir=self.home, prefix=".upload-")
                target = Path(tmp.name) / "sales.zip"
                self.manifest.unlink(missing_ok=True)
                archive.replace(target)
                self._start(tmp, target, digest, name)
                started = True
                return self.status
            finally:
                if not started:
                    self.busy.release()

    def receive(self, stream, size, name):
        if not self.busy.acquire(blocking=False):
            raise ValueError("An archive is already being imported.")
        tmp = None
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.home).free < 5 * 1024**3:
                raise ValueError("The server needs 5 GiB of free space for this import.")
            tmp = tempfile.TemporaryDirectory(dir=self.home, prefix=".upload-")
            archive = Path(tmp.name) / "sales.zip"
            digest = hashlib.sha256()
            self.status = {"state": "uploading", "name": name}
            remaining = size
            with archive.open("xb") as f:
                while remaining:
                    block = stream.read(min(remaining, 1024**2))
                    if not block:
                        raise ValueError("Upload interrupted. Please retry the entire ZIP.")
                    digest.update(block)
                    f.write(block)
                    remaining -= len(block)
            self._start(tmp, archive, digest.hexdigest(), name)
        except Exception:
            self.status = {"state": "failed", "error": "Could not receive the archive."}
            self._release(tmp)
            raise

    def _start(self, tmp, archive, digest, name):
        self.status = {
            "state": "processing",
            "name": name,
            "digest": digest,
            "stage": "Checking ZIP",
        }
        Thread(target=self._publish, args=(tmp, archive, digest, name), daemon=True).start()

    def _release(self, tmp):
        try:
            if tmp:
                tmp.cleanup()
        finally:
            self.busy.release()

    def _publish(self, tmp, archive, digest, name):
        def progress(line):
            parts = line.split()
            if len(parts) == 2 and parts[0] in ("2027-01-31", DAY_ONE):
                stage = ("Day one" if parts[0] == DAY_ONE else "Snapshot") + " · " + parts[1]
            else:
                stage = "Reading source files"
            self.status = {"state": "processing", "name": name, "digest": digest, "stage": stage}

        try:
            from dayzero.orders import Orders

            with archive.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    raise ValueError("Invalid archive digest")
            folder = self.home / ("lenskart-" + digest[:12])
            build(archive, folder, progress)
            orders = Orders(folder)
            if orders.summary["archive_sha256"] != digest or not orders.summary.get("stores"):
                raise ValueError("Invalid snapshot")
            book = SalesBook(orders)
            if DAY_ONE not in book.views:
                raise ValueError("Missing cutoff")
            marker = self.home / "active-orders.json"
            temp = Path(tmp.name) / "active.json"
            temp.write_text(json.dumps({"digest": digest, "name": name}))
            temp.replace(marker)
            book.describe({"digest": digest, "name": name})
            self.book = book
            self.status = {
                "state": "ready",
                "name": name,
                "digest": digest,
                "orders": orders.summary["totals"]["orders"],
            }
        except Exception:  # noqa: BLE001 - never return parser details to the browser
            self.status = {
                "state": "failed",
                "error": "Import failed. Check that this is a complete July–December Lenskart ZIP. The previous close is unchanged.",
            }
        finally:
            self._release(tmp)
