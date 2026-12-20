"""Time generated transfers with the Laravel container already booted."""
import json
from pathlib import Path
import platform
import subprocess

root = Path(__file__).resolve().parents[2]
report = {"platform": platform.platform(), "php": subprocess.check_output(["php", "-r", "echo PHP_VERSION;"], text=True)}
for role, flag in (("extension", f"extension={root}/target/interop/larabind.so"), ("ffi", "ffi.enable=1")):
    output = subprocess.check_output(["php", "-d", flag, Path(__file__).with_suffix(".php")], text=True)
    report[role] = json.loads(output)
print(json.dumps(report, indent=2))
