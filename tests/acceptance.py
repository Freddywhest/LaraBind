"""Replay local acceptance checks with the scanners and PHP hosts already built."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]


def run(*args):
    print(*args, flush=True)
    subprocess.run(args, cwd=root, check=True)


run(os.getenv("CARGO", "cargo"), "test", "--workspace", "--offline", "--locked")
run(os.getenv("GO", "go"), "-C", "adapters/go", "test", "-race", "./...")
run("sh", "tests/abi/run.sh")
run("php", "-d", f"extension={root}/target/interop/larabind.so", "tests/interop/check.php", "extension")
run("php", "tests/interop/check.php", "ffi")
os.environ["LARABIND_TEST_CONTAINER"] = "1"
for suite in ("discovery", "service_imports", "object_imports", "streams", "generation", "value_types", "manifest", "automated_build", "setup", "dependencies", "workspaces", "wizard", "watch", "install"):
    run(sys.executable, f"tests/bindings/{suite}.py")
run(sys.executable, "tests/laravel/build.py")
run(sys.executable, "tests/laravel/command.py")
run(sys.executable, "tests/laravel/release_setup.py")
run(sys.executable, "tests/laravel/run.py")
run(sys.executable, "tools/bindings/larabind.py", "setup", "tests/laravel/orm/setup.json")
run(sys.executable, "tests/laravel/orm/run.py")
run(sys.executable, "tests/laravel/package.py")
run(sys.executable, "tests/performance/calls.py")
