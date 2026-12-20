"""Build a local SDK and relocatable PHP host from committed sources."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def linked_libraries(image, mac):
    # Inspect load commands without loading application or host code.
    command = ["otool", "-L"] if mac else ["readelf", "-d"]
    output = subprocess.check_output([*command, image], text=True,
                                     env=os.environ | {"LC_ALL": "C"})
    if mac:
        names = [line.strip().split(" (compatibility version")[0]
                 for line in output.splitlines()[1:] if line.startswith("\t")]
        # otool also lists the image's own install name for dynamic libraries.
        if image.suffix == ".dylib":
            names.remove("@loader_path/" + image.name)
    else:
        names = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", output)
    return sorted(set(names))


def go_component(folder):
    # Source-only adapter. Reject new module dependencies pending notice review.
    env = os.environ | {"GOWORK": "off", "GOTOOLCHAIN": "local", "GOFLAGS": "", "GOPROXY": "off"}
    module = json.loads(subprocess.check_output(
        [os.getenv("GO", "go"), "mod", "edit", "-json"], cwd=folder, env=env))
    if (module["Module"]["Path"] != "larabind.local/go-adapter"
            or any(module.get(field) for field in ("Require", "Replace", "Exclude"))):
        raise ValueError("Go adapter module requires distribution and notice review")
    return {"module": module["Module"]["Path"], "go": module["Go"], "license": "MIT"}


def package(output, source=None):
    system = platform.system()
    if system not in ("Darwin", "Linux"):
        raise ValueError("unsupported host")
    mac = system == "Darwin"
    suffix = "dylib" if mac else "so"
    cc = os.getenv("CC", "cc")
    config = os.getenv("PHP_CONFIG", "php-config")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        sdk = work / "larabind"
        sdk.mkdir()
        inputs = ["LICENSE", "include", "adapters", "php-extension", "php-ffi", "core"]
        if source is None:
            source = work / "source.tar"
            subprocess.run(["git", "archive", "-o", source, "HEAD", *inputs], cwd=ROOT, check=True)
        with tarfile.open(source) as archive:
            revision = archive.pax_headers.get("comment", "")
            if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
                raise ValueError("expected git archive with revision metadata")
            for member in archive:
                if Path(member.name).parts[0] not in inputs or not (member.isfile() or member.isdir()):
                    raise ValueError("unexpected SDK archive member")
                archive.extract(member, sdk, filter="data")
        (sdk / "Cargo.toml").write_text('[workspace]\nmembers = ["core", "adapters/rust"]\nresolver = "3"\n')
        lib = sdk / "lib"
        lib.mkdir()
        cargo = os.getenv("CARGO", "cargo")
        subprocess.run([cargo, "build", "--release", "--offline", "--target-dir", work / "build"],
                       cwd=sdk / "core", check=True)
        core = lib / f"liblarabind_core.{suffix}"
        shutil.copyfile(work / "build/release" / core.name, core)
        host = lib / f"host.{suffix}"
        if mac:
            subprocess.run(["install_name_tool", "-id", "@loader_path/" + core.name, core], check=True)
            subprocess.run(["codesign", "--force", "-s", "-", core], check=True)
        common = [cc, "-std=c11", "-O2", "-fPIC", "-Iinclude"]
        flags = ["-dynamiclib", "-Wl,-install_name,@loader_path/host.dylib"] if mac else [
            "-shared", "-Wl,-rpath,$ORIGIN", "-Wl,-soname,host.so"]
        subprocess.run([*common, *flags, "adapters/php/host.c", "-Llib", "-llarabind_core",
                        "-ldl", "-pthread", "-o", host], cwd=sdk, check=True)
        includes = shlex.split(subprocess.check_output([config, "--includes"], text=True))
        flags = ["-bundle", "-undefined", "dynamic_lookup"] if mac else ["-shared", "-Wl,-rpath,$ORIGIN"]
        subprocess.run([*common, *flags, *includes, "php-extension/larabind.c", host,
                        "-o", lib / "larabind.so"], cwd=sdk, check=True)
        with (lib / "host.ffi.h").open("wb") as header:
            subprocess.run(["sed", "-e", "/^#/d", "-e", '/^extern "C" {$/d', "-e", "/^}$/d",
                            "include/larabind.h", "include/larabind_host.h"], cwd=sdk, stdout=header, check=True)
        macros = subprocess.check_output([cc, *includes, "-dM", "-E", "-x", "c", "-"],
                                         input="#include <php.h>\n", text=True)
        api = next(line.split()[2] for line in macros.splitlines() if line.startswith("#define ZEND_MODULE_API_NO "))
        metadata = json.loads(subprocess.check_output(
            [cargo, "metadata", "--format-version=1", "--offline", "--locked"], cwd=sdk))
        components = []
        for package_info in metadata["packages"]:
            if package_info["source"] is not None or not package_info["license"]:
                raise ValueError("SDK dependency requires distribution and notice review")
            components.append({k: package_info[k] for k in ("name", "version", "license")})
        provenance = {
            "source_sha256": digest(source),
            "builder_sha256": digest(Path(__file__)),
            "cargo": subprocess.check_output([cargo, "--version"], text=True).strip(),
            "rustc": subprocess.check_output([os.getenv("RUSTC", "rustc"), "-vV"], text=True).strip(),
            "cc": subprocess.check_output([cc, "--version"], text=True).splitlines()[0],
            "go_adapter": go_component(sdk / "adapters/go"),
            "dynamic_dependencies": {
                image.name: linked_libraries(image, mac) for image in (core, host, lib / "larabind.so")
            },
            "rust_packages": sorted(components, key=lambda item: item["name"]),
        }
        manifest = {
            "provenance": provenance,
            "revision": revision, "os": system, "machine": platform.machine(),
            "php_api": api, "zts": "#define ZTS " in macros,
            "php_version": subprocess.check_output([config, "--version"], text=True).strip(),
            "files": {str(p.relative_to(sdk)): digest(p) for p in sorted(sdk.rglob("*")) if p.is_file()},
        }
        (sdk / "sdk.json").write_text(json.dumps(manifest, indent=2) + "\n")
        candidate = work / "sdk.tar.gz"
        with tarfile.open(candidate, "w:gz") as archive:
            archive.add(sdk, arcname="larabind")
        candidate.replace(output)
    print(digest(output), output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path, help="trusted SDK source tar from git archive")
    args = parser.parse_args()
    package(args.output, args.source)
