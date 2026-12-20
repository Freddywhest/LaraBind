"""Switch two prebuilt generations under isolated FPM masters and roll back."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from generation import ROOT, TOOL, TARGET, PHP, command

sys.path.insert(0, str(ROOT / "tests/interop"))
from fpm import request, PHP_FPM

EXTENSION = ROOT / "target/interop/larabind.so"
SCRIPT = Path(__file__).with_name("release_worker.php").resolve()


@contextmanager
def pool(output, backend):
    digest = json.loads((output / "current.json").read_text())["build"]
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        listener = folder / "pool.sock"
        config = folder / "fpm.conf"
        config.write_text(
            f"[global]\nerror_log = {folder}/fpm.log\ndaemonize = no\n"
            f"[test]\nlisten = {listener}\nlisten.mode = 0600\npm = static\npm.max_children = 1\n"
            f"env[LARABIND_RELEASE_ROOT] = {output}\nenv[LARABIND_RELEASE_PIN] = {digest}\n"
        )
        flag = f"extension={EXTENSION}" if backend == "extension" else "ffi.enable=true"
        with subprocess.Popen([PHP_FPM, "-n", "-F", "-d", flag, "-y", config]) as process:
            try:
                deadline = time.monotonic() + 10
                while not listener.exists():
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("FPM startup failed")
                    time.sleep(.05)

                def probe(expected):
                    stdout, stderr = request(listener, SCRIPT, backend)
                    pid, pin, value = json.loads(stdout.split("\r\n\r\n", 1)[1])
                    if stderr or pin != digest or value != expected:
                        raise RuntimeError("worker did not serve the selected release")
                    return pid

                yield probe
            finally:
                if process.poll() is None:
                    process.send_signal(signal.SIGQUIT)
                    try:
                        process.wait(10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        raise


def deploy(output, bundle):
    command([sys.executable, TOOL.with_name("install.py"), bundle, "--sha256", bundle.name,
             "--output", output, "--extension", EXTENSION], PATH="", PHP=shutil.which(PHP))


with tempfile.TemporaryDirectory(dir=TARGET) as directory:
    app = Path(directory) / "app"
    output = Path(directory) / "runtime"
    command([sys.executable, TOOL, "init", app, "--yes", "--rust", "plain", "--go", "plain",
             "--extension", EXTENSION])
    settings = app / "setup.json"
    settings.write_text(json.dumps(json.loads(settings.read_text()) | {"release": True}))
    setup = [sys.executable, TOOL, "setup", settings]
    first = Path(command(setup).strip())
    rust = app / "rust/lib.rs"
    rust.write_text(rust.read_text().replace("{ input }", '{ format!("v2-{input}") }'))
    second = Path(command(setup).strip())
    for backend in ("extension", "ffi"):
        deploy(output, first)
        with pool(output, backend) as old:
            pids = {old("worker")}
            deploy(output, second)
            with pool(output, backend) as new:
                pids.add(new("v2-worker"))
                if old("worker") not in pids:
                    raise RuntimeError("prior worker changed during upgrade")
                deploy(output, first)
                with pool(output, backend) as restored:
                    pids.add(restored("worker"))
                    if len(pids) != 3 or new("v2-worker") not in pids:
                        raise RuntimeError("unexpected worker replacement")
        print(backend, "verified upgrade and rollback across three FPM pools")
