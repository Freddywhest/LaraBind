"""Isolated external comparison programs. Never imported by application tooling."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

here = Path(__file__).resolve().parent
results = {}
with tempfile.TemporaryDirectory() as tmp:
    for language, compiler in (
        ("rust", ["rustc", "-O", here / "baseline.rs"]),
        ("go", ["go", "build", here / "baseline.go"]),
    ):
        binary = Path(tmp) / language
        subprocess.run([*compiler[:-1], "-o", binary, compiler[-1]], check=True)
        for workload in ("identity", "invert"):
            env = dict(os.environ, BENCH_WORKLOAD=workload)
            direct = subprocess.check_output([binary], text=True, env=env)
            with subprocess.Popen([binary, "serve"], text=True, env=env, stdout=subprocess.PIPE) as server:
                try:
                    address = server.stdout.readline().strip()
                    if not address.startswith("127.0.0.1:"):
                        raise RuntimeError("benchmark service unavailable")
                    response = subprocess.check_output(["php", here / "http.php", address, workload], text=True, timeout=60)
                    results.setdefault(language, {})[workload] = {"standalone_ns": list(map(float, direct.split())),
                                         "http_ns": json.loads(response)}
                finally:
                    server.terminate()
print(json.dumps(results, indent=2))
