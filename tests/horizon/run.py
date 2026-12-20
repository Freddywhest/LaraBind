"""Isolated Laravel Redis and Horizon acceptance. No application queues are touched."""
import os
import json
import signal
import sys
from pathlib import Path
import secrets
import subprocess
import tempfile
import time

HERE = Path(__file__).parent.resolve()
ROOT = HERE.parents[1]
IMAGE = "redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe"


def supervised(backend, base, port, env):
    # Only our disposable application and its child workers inherit this configuration.
    (base / "artisan").write_text("<?php define('LARABIND_HORIZON_FIXTURE', true); require "
                                  + json.dumps(str(HERE / "worker.php")) + ";")
    (base / "php.ini").write_text(backend + "\n")
    env = env | {"PHPRC": str(base / "php.ini"), "FIXTURE_REDIS_PORT": port,
                 "FIXTURE_BACKEND": "extension" if backend.startswith("extension=") else "ffi"}
    def command(mode):
        return subprocess.run(["php", "artisan", mode], cwd=base, env=env, text=True,
                              capture_output=True, timeout=12)
    def safe(text):
        return text.replace(env["FIXTURE_REDIS_PASSWORD"], "[redacted]")[-1000:]
    start = command("seed")
    if start.returncode or "ready" not in start.stdout:
        raise RuntimeError(safe(start.stdout + start.stderr))
    with (base / "supervisor.log").open("w") as log:
        master = subprocess.Popen(["php", "artisan", "horizon"], env=env, cwd=base,
                                  stdout=log, stderr=log, start_new_session=True)
        try:
            for _ in range(55):
                time.sleep(1)
                if master.poll() is not None:
                    break
                probe = command("check")
                if probe.returncode:
                    raise RuntimeError(safe(probe.stdout + probe.stderr))
                if "recovered" in probe.stdout:
                    print(backend, "Horizon master replaced supervisor and worker, native retry passed", flush=True)
                    return
            raise RuntimeError(safe((base / "supervisor.log").read_text()))
        finally:
            if master.poll() is None:
                master.send_signal(signal.SIGINT)
                try:
                    master.wait(12)
                except subprocess.TimeoutExpired:
                    os.killpg(master.pid, signal.SIGTERM)
                    master.wait(8)


def exercise(backend, driver):
    password = secrets.token_hex(32)
    env = os.environ | {"FIXTURE_REDIS_PASSWORD": password}
    cid = subprocess.check_output(["docker", "run", "-d", "--rm", "--pull", "never",
        "-p", "127.0.0.1::6379", "-e", "FIXTURE_REDIS_PASSWORD", IMAGE, "sh", "-ec",
        'exec redis-server --save "" --appendonly no --requirepass "$FIXTURE_REDIS_PASSWORD"'],
        env=env, text=True).strip()
    try:
        port = subprocess.check_output(["docker", "port", cid, "6379/tcp"], text=True).strip().split(":")[-1]
        for _ in range(50):
            if "Ready to accept connections" in subprocess.check_output(["docker", "logs", cid], text=True):
                break
            time.sleep(.1)
        with tempfile.TemporaryDirectory(dir=ROOT / "target") as tmp:
            base = Path(tmp)
            for folder in ("bootstrap/cache", "storage/logs", "config"):
                (base / folder).mkdir(parents=True)
            (base / "composer.json").write_text('{"autoload":{"psr-4":{"App\\\\":"app/"}}}')
            if driver == "supervised":
                return supervised(backend, base, port, env)
            for mode, expected in [("enqueue", "enqueued"), ("interrupt", ""), ("consume", "verified")]:
                result = subprocess.run(["php", "-d", backend, HERE / "worker.php", base, port, mode, driver],
                                        env=env, cwd=base, text=True, capture_output=True, timeout=45)
                if result.returncode != (77 if mode == "interrupt" else 0) or expected not in result.stdout:
                    raise RuntimeError((result.stdout + result.stderr).replace(password, "[redacted]")[:1300])
                if mode == "interrupt":
                    time.sleep(3.1)  # Let the unacknowledged Redis reservation expire.
            print(backend, driver, "260 jobs, retry and process replacement passed", flush=True)
    finally:
        subprocess.run(["docker", "stop", "-t", "2", cid], check=True, stdout=subprocess.DEVNULL)


for flag in [f"extension={ROOT}/target/interop/larabind.so", "ffi.enable=1"]:
    for command in (("supervised",) if "--supervised" in sys.argv else ("horizon", "queue", "supervised")):
        exercise(flag, command)
