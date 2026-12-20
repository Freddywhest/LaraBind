"""Run the Linux release extension and FFI from relocated ELF artifacts."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "target"


def verify_linkage(image, expected, env):
    output = subprocess.check_output(["ldd", str(image)], text=True, env=env)
    for line in output.splitlines():
        dependency, separator, location = line.strip().partition(" => ")
        if separator and dependency == expected.name:
            path = Path(location.rsplit(" (", 1)[0])
            if path.resolve() == expected:
                return
    raise RuntimeError(f"{expected} not resolved from {image}:\n{output}")


def main():
    with tempfile.TemporaryDirectory(prefix="larabind-relocated-") as parent:
        target = Path(parent) / "release bundle"
        modules = target / "interop"
        release = target / "release"
        release.mkdir(parents=True)
        core = release / "liblarabind_core.so"
        shutil.copyfile(SOURCE / "release" / core.name, core)
        shutil.copytree(SOURCE / "interop/packaging/aggregate", modules / "packaging/aggregate")
        for name in ("host.so", "larabind.so", "host.ffi.h"):
            shutil.copyfile(SOURCE / "interop" / name, modules / name)

        env = os.environ.copy()
        env.pop("LD_LIBRARY_PATH", None)
        env.update(LARABIND_TEST_ARTIFACTS=str(modules), LARABIND_LAYOUT="aggregate")
        verify_linkage(modules / "host.so", core, env)
        verify_linkage(modules / "larabind.so", modules / "host.so", env)
        for backend in ("extension", "ffi"):
            cli = ["php"]
            if backend == "extension":
                cli += ["-d", f"extension={modules / 'larabind.so'}"]
            subprocess.run([*cli, "tests/interop/check.php", backend], cwd=ROOT, env=env, check=True)

    print("Relocated ELF dependency and six-direction fixtures passed for both backends.")


if __name__ == "__main__":
    main()
