"""Require completion markers because Laravel may render an exception and exit zero."""
from pathlib import Path
import subprocess
import sys

here = Path(__file__).parent.resolve()
extension = here.parents[1] / "target/interop/larabind.so"
subprocess.run([sys.executable, here / "http.py"], check=True)
subprocess.run([sys.executable, here / "recovery.py"], check=True)
for flag in (f"extension={extension}", "ffi.enable=1"):
    for name, marker in [
        ("database", "Eloquent transaction passed"),
        ("guards", "Laravel guards passed"),
        ("tasks", "Laravel tasks passed"),
        ("stream", "Stream passed 1073741824 a78935a6648817709506b8cab46afc65c8a13e1c22ad4ef148db69ad631afe48"),
    ]:
        result = subprocess.run(["php", "-d", flag, here / f"{name}.php"], text=True, capture_output=True, timeout=120)
        if result.returncode or result.stdout.strip() != marker:
            raise RuntimeError(f"{name} failed: {result.stdout} {result.stderr}")
        print(flag, marker)
