"""Exercise the installed SDK from a path outside the source checkout."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def test_package():
    with tempfile.TemporaryDirectory(prefix="sdk test ") as tmp:
        root = Path(tmp)
        from runpy import run_path
        inspect_go = run_path(str(ROOT / "tools/package_sdk.py"))["go_component"]
        (root / "go.mod").write_text(
            "module larabind.local/go-adapter\n\ngo 1.25\nrequire example.org/unreviewed v1.0.0\n")
        try:
            inspect_go(root)
        except ValueError as error:
            if "notice review" not in str(error):
                raise
        else:
            raise RuntimeError("unreviewed Go dependency accepted")
        artifact = root / "sdk.tar.gz"
        subprocess.run([sys.executable, ROOT / "tools/package_sdk.py", artifact, *sys.argv[1:]], check=True)
        with tarfile.open(artifact) as archive:
            archive.extractall(root, filter="data")
        sdk = root / "larabind"
        manifest = json.loads((sdk / "sdk.json").read_bytes())
        evidence = manifest["provenance"]
        if (evidence["builder_sha256"] != hashlib.sha256((ROOT / "tools/package_sdk.py").read_bytes()).hexdigest()
                or len(bytes.fromhex(evidence["source_sha256"])) != 32
                or not all(evidence[key] for key in ("cargo", "rustc", "cc"))
                or [(p["name"], p["license"]) for p in evidence["rust_packages"]]
                != [("larabind-core", "MIT"), ("larabind-rust-adapter", "MIT")]):
            raise RuntimeError("invalid SDK build provenance")
        mac = platform.system() == "Darwin"
        suffix = "dylib" if mac else "so"
        prefix = "@loader_path/" if mac else ""
        core, host = f"liblarabind_core.{suffix}", f"host.{suffix}"
        linked = evidence["dynamic_dependencies"]
        if (set(linked) != {core, host, "larabind.so"} or prefix + host not in linked["larabind.so"]
                or prefix + core not in linked[host] or not linked[core]
                or any(prefix + image in names for image, names in linked.items())
                or evidence["go_adapter"] != {"module": "larabind.local/go-adapter", "go": "1.25", "license": "MIT"}):
            raise RuntimeError("incomplete SDK dependency inventory")
        if "--source" in sys.argv:
            source = Path(sys.argv[sys.argv.index("--source") + 1])
            if hashlib.sha256(source.read_bytes()).hexdigest() != evidence["source_sha256"]:
                raise RuntimeError("SDK source mismatch")
        files = {str(p.relative_to(sdk)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sdk.rglob("*") if p.is_file() and p.name != "sdk.json"}
        if files != manifest["files"] or not (sdk / "LICENSE").is_file():
            raise RuntimeError("invalid SDK file inventory")
        subprocess.run(["cargo", "test", "--locked", "--offline", "--workspace"], cwd=sdk, check=True)
        subprocess.run([os.getenv("GO", "go"), "test", "./..."], cwd=sdk / "adapters/go",
                       env=os.environ | {"GOCACHE": str(root / "go-cache")}, check=True)
        for cc, lang in (("cc", "c"), ("c++", "c++")):
            subprocess.run([cc, "-x", lang, "-Iinclude", "-fsyntax-only", ROOT / "tests/abi/header.c"],
                           cwd=sdk, check=True)
        lib = sdk / "lib"
        suffix = "dylib" if platform.system() == "Darwin" else "so"
        fixture = sdk / "tests/interop"
        fixture.mkdir(parents=True)
        for name in ("check.php", "module_layout.php", "native_objects.php", "streams.php"):
            shutil.copyfile(ROOT / "tests/interop" / name, fixture / name)
        for role in ("rust", "go"):
            name = f"{role}.{suffix}"
            shutil.copyfile(ROOT / "target/interop" / name, lib / name)
        env = {k: v for k, v in os.environ.items() if k not in (
            "DYLD_LIBRARY_PATH", "LD_LIBRARY_PATH", "LARABIND_LAYOUT", "LARABIND_SPLIT")}
        env["LARABIND_TEST_ARTIFACTS"] = str(lib)
        for backend, flag in (("extension", f"extension={lib}/larabind.so"), ("ffi", "ffi.enable=1")):
            subprocess.run(["php", "-d", flag, fixture / "check.php", backend], cwd=sdk, env=env, check=True)


if __name__ == "__main__":
    test_package()
