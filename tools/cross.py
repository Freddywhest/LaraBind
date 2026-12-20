"""Cross-compile the LaraBind FFI host and conformance providers from Apple Silicon."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "linux-arm64": ("aarch64-unknown-linux-gnu", "aarch64-linux-gnu.2.31", "arm64"),
    "linux-amd64": ("x86_64-unknown-linux-gnu", "x86_64-linux-gnu.2.31", "amd64"),
    "darwin-amd64": ("x86_64-apple-darwin", None, "amd64"),
}


def build(target):
    triple, zig, goarch = TARGETS[target]
    system = target.split("-")[0]
    out = ROOT / "target/cross" / target
    out.mkdir(parents=True, exist_ok=True)
    suffix = "so" if zig else "dylib"
    env = os.environ.copy()
    env["ZIG_GLOBAL_CACHE_DIR"] = str(ROOT / "target/cross/cache")
    if zig:
        env.pop("SDKROOT", None)
        env.pop("MACOSX_DEPLOYMENT_TARGET", None)
    with tempfile.TemporaryDirectory(prefix="larabind-cc-") as tmp:
        linker = Path(tmp) / "cc"
        compiler = f"zig cc -target {zig}" if zig else "clang -arch x86_64"
        linker.write_text(f'#!/bin/sh\nexec {compiler} "$@"\n')
        if target == "linux-arm64":
            # Zig lacks this linker workaround. Restrict this test build to
            # modern ARMv8.2+ CPUs (excludes affected Cortex-A53 chips).
            compiler += " -mcpu=neoverse_n1"
            linker.write_text(
                '#!/bin/bash\nargs=()\nfor arg in "$@"; do\n'
                '  [[ "$arg" == "-Wl,--fix-cortex-a53-843419" ]] || args+=("$arg")\n'
                'done\nexec ' + compiler + ' "${args[@]}"\n'
            )
        linker.chmod(0o700)
        env["CARGO_TARGET_" + triple.upper().replace("-", "_") + "_LINKER"] = str(linker)
        subprocess.run(["cargo", "build", "--locked", "--release", "--workspace", "--target", triple],
                       cwd=ROOT, env=env, check=True)
        release = ROOT / "target" / triple / "release"
        core = f"liblarabind_core.{suffix}"
        shutil.copyfile(release / core, out / core)
        shutil.copyfile(release / f"liblarabind_interop_rust.{suffix}", out / f"rust.{suffix}")
        if zig:
            flags = ["-shared", "-Wl,-rpath,$ORIGIN", "-ldl", "-pthread"]
        else:
            subprocess.run(["install_name_tool", "-id", "@rpath/" + core, out / core], check=True)
            flags = ["-dynamiclib", "-Wl,-rpath,@loader_path"]
        subprocess.run([linker, "-O2", "-fPIC", "-std=c11", "-Iinclude", "adapters/php/host.c",
                        f"-L{out}", "-llarabind_core", *flags, "-o", out / f"host.{suffix}"],
                       cwd=ROOT, env=env, check=True)
        subprocess.run([os.getenv("GO", "go"), "build", "-mod=readonly", "-buildmode=c-shared",
                        "-o", out / f"go.{suffix}", "."], cwd=ROOT / "tests/interop/go",
                       env=env | {"GOOS": system, "GOARCH": goarch, "CGO_ENABLED": "1", "CC": str(linker)},
                       check=True)
    declarations = [
        line for name in ("larabind.h", "larabind_host.h")
        for line in (ROOT / "include" / name).read_text().splitlines()
        if not line.startswith("#") and line not in ('extern "C" {', '}')
    ]
    (out / "host.ffi.h").write_text("\n".join(declarations) + "\n")
    for name in (core, f"rust.{suffix}", f"go.{suffix}", f"host.{suffix}"):
        with (out / name).open("rb") as binary:
            header = binary.read(20)
        if zig:
            valid = (header[:6] == b"\x7fELF\x02\x01" and
                     int.from_bytes(header[16:18], "little") == 3 and
                     int.from_bytes(header[18:20], "little") == (183 if goarch == "arm64" else 62))
        else:
            valid = (header[:8] == bytes.fromhex("cffaedfe07000001") and
                     int.from_bytes(header[12:16], "little") == 6)
        if not valid:
            raise ValueError(f"wrong shared library format for {target}: {name}")
    (out / "target.json").write_text(json.dumps({"target": target, "rust": triple, "compiler": compiler}) + "\n")
    print(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=TARGETS)
    build(parser.parse_args().target)
