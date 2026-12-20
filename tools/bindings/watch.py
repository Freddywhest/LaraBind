"""Supervise development workers pinned to one verified native bundle."""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

from build import activate, output_lock, prepare

POLL_SECONDS = 0.25
WORKER_TIMEOUT = 5
IGNORED_DIRS = {".git", "target", "vendor", "node_modules", "__pycache__"}


def fingerprint(paths, output, settings):
    files = set()
    for path in paths:
        if path.is_relative_to(output):
            continue
        if not path.is_dir():
            files.add(path)
            continue
        for directory, dirs, names in os.walk(path):
            parent = Path(directory)
            dirs[:] = [name for name in dirs if name not in IGNORED_DIRS
                       and not name.startswith("larabind_generated_")
                       and not (parent / name).is_symlink()
                       and not (parent / name).is_relative_to(output)]
            files.update(parent / name for name in names if not (parent / name).is_symlink())
    files.discard(settings)
    contents = {}
    for file in sorted(files):
        try:
            if file.is_file():
                with file.open("rb") as stream:
                    contents[file] = hashlib.file_digest(stream, "sha256").digest()
        except FileNotFoundError:
            continue
    return contents


def stop_worker(worker):
    if worker is None:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(worker.pid, sig)
        except ProcessLookupError:
            break
        deadline = time.monotonic() + WORKER_TIMEOUT
        while time.monotonic() < deadline:
            worker.poll()
            try:
                os.killpg(worker.pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            continue
        break
    worker.wait()


@dataclass(frozen=True)
class Generation:
    bundle: Path
    manifest: str


def start_worker(command, root, generation, stopping, index, count):
    with tempfile.TemporaryDirectory(prefix=".worker-", dir=generation.bundle.parent) as temp:
        ready = Path(temp) / "ready"
        worker = subprocess.Popen(command, cwd=root, start_new_session=True, env=os.environ | {
            "LARABIND_WORKER_INDEX": str(index),
            "LARABIND_WORKER_COUNT": str(count),
            "POLYBIND_BUNDLE": str(generation.bundle),
            "POLYBIND_BUNDLE_SHA256": generation.bundle.name,
            "POLYBIND_READY_FILE": str(ready),
            "LARABIND_BUNDLE": str(generation.bundle),
            "LARABIND_BUNDLE_SHA256": generation.bundle.name,
            "LARABIND_READY_FILE": str(ready),
        })
        try:
            deadline = time.monotonic() + WORKER_TIMEOUT
            while not stopping() and time.monotonic() < deadline:
                if worker.poll() is not None:
                    raise ValueError(f"worker exited before readiness (status {worker.returncode})")
                if ready.is_file():
                    return worker
                time.sleep(0.05)
            raise ValueError("worker did not report readiness")
        except BaseException:
            stop_worker(worker)
            raise


def stop_pool(pool):
    for worker in pool:
        stop_worker(worker)
    pool.clear()


def start_pool(command, root, generation, stopping, count):
    pool = []
    try:
        for index in range(count):
            if stopping():
                raise ValueError("worker startup interrupted")
            pool.append(start_worker(command, root, generation, stopping, index, count))
        if any(worker.poll() is not None for worker in pool):
            raise ValueError("worker exited while starting pool")
        return pool
    except BaseException:
        stop_pool(pool)
        raise


def supervise(settings, args, roots, command, discover, tags, canonical):
    stopping = False

    def request_stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    def stopped():
        return stopping

    if not command:
        raise ValueError("watch requires a worker command in setup settings")
    root = settings.parent
    paths = [*(root / path for path in (roots or ["."])), args.project]
    paths.extend(args.project.with_suffix(s) for s in (".streams.json", ".objects.json"))
    if args.php_bootstrap is not None:
        paths.append(args.php_bootstrap)
    if args.rust_manifest is not None:
        paths.append(args.rust_manifest.parent)
    if args.go_module is not None:
        paths.append(args.go_module)
    paths = [path.resolve() for path in paths]
    pool = []
    active = None
    observed = attempted = None
    if any(path.is_relative_to(args.output) for path in paths):
        raise ValueError("watch output must not contain watched source roots")
    handler = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        with output_lock(args.output):
            try:
                while not stopping:
                    latest = fingerprint(paths, args.output, settings)
                    if latest == observed and latest != attempted:
                        attempted = latest
                        try:
                            discovery = discover(args.project)
                            bundle = prepare(discovery, args, tags, canonical)
                            if stopping or fingerprint(paths, args.output, settings) != latest:
                                continue
                            candidate = Generation(bundle, discovery["manifest"]["sha256"])
                        except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
                            print(f"larabind watch: rebuild failed: {error}", flush=True)
                            continue

                        stop_pool(pool)
                        try:
                            pool = start_pool(command, root, candidate, stopped, args.worker_count)
                            if stopping:
                                break
                            if fingerprint(paths, args.output, settings) != latest:
                                attempted = None
                                raise ValueError("sources changed during worker startup")
                            activate(candidate.bundle, candidate.manifest, canonical)
                        except (OSError, ValueError) as error:
                            stop_pool(pool)
                            print(f"larabind watch: restart failed: {error}", flush=True)
                            if active is not None and not stopping:
                                try:
                                    pool = start_pool(command, root, active, stopped, args.worker_count)
                                except (OSError, ValueError) as restore:
                                    print(f"larabind watch: previous worker restart failed: {restore}", flush=True)
                        else:
                            active = candidate
                            print(f"larabind watch: active {active.bundle.name}", flush=True)
                    failed = next((w for w in pool if w.poll() is not None), None)
                    if failed is not None:
                        print(f"larabind watch: worker exited (status {failed.returncode}); waiting for a source edit",
                              flush=True)
                        stop_pool(pool)
                    observed = latest
                    time.sleep(POLL_SECONDS)
            finally:
                stop_pool(pool)
    finally:
        for sig, previous in handler.items():
            signal.signal(sig, previous)
