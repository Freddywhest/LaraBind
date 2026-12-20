"""Exercise real Artisan and worker boots without consuming external jobs."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/bindings"))
from wizard import scaffold

with tempfile.TemporaryDirectory(dir=ROOT / "target") as tmp:
    base = Path(tmp)
    for name in ["config", "storage/logs", "bootstrap/cache", "native"]:
        (base / name).mkdir(parents=True)
    (base / "composer.json").write_text('{"autoload":{"psr-4":{"App\\\\":"app/"}}}')
    shutil.copyfile(Path(__file__).with_suffix(".php"), base / "artisan")
    workspace = base / "native"
    scaffold(workspace, dict(modes={"rust": "plain"}, project="project.json", output="build",
                             extension=str(ROOT / "target/interop/larabind.so")))
    env = os.environ | {"APP_ENV": "testing", "TEST_AUTOLOAD": str(ROOT / "tests/laravel/vendor/autoload.php")}
    args = ["php", "artisan", "larabind:watch"]
    denied = subprocess.run(args, env=env | {"APP_ENV": "production"}, cwd=base, capture_output=True, timeout=10)
    assert denied.returncode and b"local development" in denied.stdout
    log = base / "supervisor.log"
    observed = base / "observed"
    pointer = workspace / "build/current.json"
    with log.open("w") as out:
        proc = subprocess.Popen(args, cwd=base, env=env, stdout=out, stderr=out)
    def wait(check):
        for _ in range(600):
            if proc.poll() is not None:
                break
            if check():
                return
            time.sleep(.1)
        raise RuntimeError(log.read_text()[-1400:])
    try:
        wait(lambda: pointer.exists() and observed.exists() and "first" in observed.read_text())
        old = pointer.read_bytes()
        pid = observed.read_text().split()[0]
        source = workspace / "rust/lib.rs"
        valid = source.read_text()
        source.write_text("invalid Rust")
        wait(lambda: "failed" in log.read_text())
        size = observed.stat().st_size
        wait(lambda: observed.stat().st_size > size)
        assert pointer.read_bytes() == old and observed.read_text().splitlines()[-1] == pid + " first"
        source.write_text(valid.replace("{ input }", '{ format!("{input}-updated") }'))
        wait(lambda: pointer.read_bytes() != old and "first-updated" in observed.read_text())
        assert observed.read_text().splitlines()[-1].split()[0] != pid
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=20)
    print("Artisan watch, queue loop, failed build isolation and worker replacement passed")
