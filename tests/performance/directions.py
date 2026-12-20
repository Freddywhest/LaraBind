"""Collect checked in-process timings for direct, nested and callback calls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import platform
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]


def measure(backend):
    flag = f"extension={ROOT}/target/interop/larabind.so" if backend == "extension" else "ffi.enable=1"
    data = subprocess.check_output(["php", "-d", flag, Path(__file__).with_suffix(".php"), backend],
                                   text=True, timeout=120)
    paths = json.loads(data)
    if len(paths) != 6 or any(len(entry["samples_ns"]) != 1000 for entry in paths.values()):
        raise ValueError("incomplete benchmark")
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=1)
    args = parser.parse_args()
    report = {"platform": platform.platform(), "php": subprocess.check_output(
        ["php", "-r", "echo PHP_VERSION;"], text=True), "warmups": 50, "samples": 1000,
        "batch": 16, "workers": args.workers}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for backend in ("extension", "ffi"):
            start = time.monotonic_ns()
            runs = list(pool.map(measure, [backend] * args.workers))
            report[backend] = {"wall_ns": time.monotonic_ns() - start, "runs": runs}
    print(json.dumps(report))


if __name__ == "__main__":
    main()
