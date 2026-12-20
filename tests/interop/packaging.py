"""Compare two equivalent module layouts on the active development host."""

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "target/interop/packaging"
DARWIN = sys.platform == "darwin"
SUFFIX = "dylib" if DARWIN else "so"
CARGO = os.environ.get("CARGO", "cargo")
GO = os.environ.get("GO", "go")
PHP = os.environ.get("PHP", "php")
REGISTER = "_polybind_register_v1" if DARWIN else "polybind_register_v1"


def command(args, cwd=ROOT, extra_env=None):
    result = subprocess.run(
        args, cwd=cwd, env=os.environ | (extra_env or {}),
        capture_output=True, text=True, timeout=180,
    )
    if result.returncode:
        raise RuntimeError(f"{args!r} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def build(layout, profile):
    destination = OUT / layout
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{layout}-build-", dir=OUT) as directory:
        staging = Path(directory)
        start = perf_counter()
        variants = (("", "aggregate"),) if layout == "aggregate" else (("", ""), ("-secondary", "split"))
        for suffix, feature in variants:
            rust = [CARGO, "build", "--locked", "--offline", "-p", "larabind-interop-rust"]
            if profile == "release":
                rust.append("--release")
            if feature:
                rust += ["--features", feature]
            command(rust, extra_env={"CARGO_TARGET_DIR": str(staging / "rust")})
            (staging / "rust" / profile / f"liblarabind_interop_rust.{SUFFIX}").replace(
                staging / f"rust{suffix}.{SUFFIX}"
            )

            define = {"aggregate": "PB_AGGREGATED_PROBE", "split": "PB_SPLIT_PROBE"}.get(feature)
            flags = os.environ.get("CGO_CFLAGS", "")
            if define:
                flags += f" -D{define}"
            go_flags = ["-ldflags=-s -w"] if profile == "release" else []
            command(
                [GO, "build", *go_flags, "-mod=readonly", "-buildmode=c-shared",
                 "-o", str(staging / f"go{suffix}.{SUFFIX}"), "."],
                ROOT / "tests/interop/go",
                {"GOTOOLCHAIN": "local", "CGO_ENABLED": "1",
                 "GOCACHE": str(staging / "go-cache"), "CGO_CFLAGS": flags},
            )
        elapsed = perf_counter() - start
        for artifact in staging.glob(f"*.{SUFFIX}"):
            artifact.replace(destination / artifact.name)
    return elapsed


def artifacts(layout):
    expected = 2 if layout == "aggregate" else 4
    found = sorted((OUT / layout).glob(f"*.{SUFFIX}"))
    if len(found) != expected:
        raise RuntimeError(f"{layout}: expected {expected} shared libraries, found {len(found)}")
    measured = []
    for path in found:
        nm_args = ["nm", "-gU"] if DARWIN else ["nm", "-D", "--defined-only"]
        lines = command([*nm_args, str(path)]).splitlines()
        symbols = [line.split()[-1] for line in lines if len(line.split()) >= 3]
        if symbols.count(REGISTER) != 1:
            raise RuntimeError(f"{path} must expose exactly one LaraBind registration symbol")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        measured.append({
            "name": path.name, "bytes": path.stat().st_size, "defined_global_symbols": len(symbols),
            "sha256": digest,
        })
    return measured


def sample(backend, layout):
    args = [PHP]
    if backend == "extension":
        args += ["-d", f"extension={ROOT / 'target/interop/larabind.so'}"]
    args += ["tests/interop/check.php", backend]
    output = command(args, extra_env={"LARABIND_LAYOUT": layout, "LARABIND_MEASURE": "1"})
    marker = next(line for line in output.splitlines() if line.startswith("packaging "))
    values = json.loads(marker.removeprefix("packaging "))
    if values["layout"] != layout:
        raise RuntimeError("Fixture selected a different layout")
    return values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=["debug", "release"], default=os.environ.get("LARABIND_PROFILE", "debug"))
    parser.add_argument("--samples", type=int, default=12, help="fresh PHP processes per backend and layout")
    parser.add_argument("--build-repeats", type=int, default=2, help="fresh compiler caches per layout")
    args = parser.parse_args()
    if args.samples < 1 or args.build_repeats < 1:
        parser.error("sample and build counts must be positive")
    OUT.mkdir(parents=True, exist_ok=True)

    layouts = ["aggregate", "split"]
    timing = defaultdict(list)
    for index in range(args.build_repeats):
        for layout in layouts[::(-1 if index % 2 else 1)]:
            timing[layout].append(round(build(layout, args.profile), 3))
    report = {
        layout: {"build_seconds": timing[layout], "artifacts": artifacts(layout), "cli": {}}
        for layout in layouts
    }

    for backend in ("extension", "ffi"):
        runs = defaultdict(list)
        for index in range(args.samples):
            for layout in layouts[::(-1 if index % 2 else 1)]:
                runs[layout].append(sample(backend, layout))
        for layout in layouts:
            report[layout]["cli"][backend] = {
                "samples": len(runs[layout]),
                "median_load_ms": round(median([v["load_ns"] for v in runs[layout]]) / 1_000_000, 3),
                "median_peak_rss_mib": round(median([v["rss_bytes"] for v in runs[layout]]) / 1_048_576, 3),
            }
    print(json.dumps({"profile": args.profile, "layouts": report}, indent=2))


if __name__ == "__main__":
    main()
