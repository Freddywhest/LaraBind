"""Install an authenticated, compiler-free host SDK into a new directory."""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import tarfile
import tempfile

from bundle import file_digest
from install import authenticate

MAX_SIZE = 128 * 1024 * 1024


def unpack(data, root):
    total = 0
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            path = Path(member.name)
            total += member.size
            if (not path.parts or path.parts[0] != "larabind" or ".." in path.parts
                    or member.name != str(path) or not (member.isdir() or member.isfile())
                    or path in seen or len(seen) >= 8192 or member.size < 0 or total > MAX_SIZE):
                raise ValueError("invalid or oversized SDK member")
            seen.add(path)
            archive.extract(member, root, filter="data")
    sdk = root / "larabind"
    metadata = json.loads((sdk / "sdk.json").read_bytes())
    inventory = {str(p.relative_to(sdk)): file_digest(p) for p in sdk.rglob("*")
                 if p.is_file() and p != sdk / "sdk.json"}
    suffix = "dylib" if platform.system() == "Darwin" else "so"
    mandatory = {"lib/larabind.so", "lib/host.ffi.h", "lib/host." + suffix,
                 "lib/liblarabind_core." + suffix, "LICENSE"}
    if inventory != metadata["files"] or not mandatory.issubset(inventory):
        raise ValueError("invalid SDK inventory")
    return sdk, metadata


def install(args):
    target = args.output.absolute()
    if target.is_symlink() or target.exists():
        raise ValueError("select a new SDK directory")
    with args.archive.open("rb") as source:
        data = source.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise ValueError("oversized SDK")
    authenticate(data, args)
    php = os.environ.get("PHP", "php")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        sdk, meta = unpack(data, Path(tmp))
        if meta["os"] != platform.system() or meta["machine"] != platform.machine():
            raise ValueError("incompatible SDK target")
        info = subprocess.run([php, "-n", "-r", "phpinfo(INFO_GENERAL);"], capture_output=True,
                              check=True, timeout=15, text=True).stdout.splitlines()
        if (f"PHP Version => {meta['php_version']}" not in info
                or f"PHP Extension => {meta['php_api']}" not in info
                or type(meta["zts"]) is not bool
                or "Thread Safety => " + ("enabled" if meta["zts"] else "disabled") not in info):
            raise ValueError("incompatible PHP version, API or thread mode")
        probe = subprocess.run([php, "-n", "-d", f"extension={sdk / 'lib/larabind.so'}",
                                "-r", "echo larabind_host_close(larabind_host_open());"],
                               capture_output=True, timeout=15)
        if probe.returncode or probe.stdout != b"0" or probe.stderr:
            raise ValueError("SDK failed PHP extension startup")
        if target.exists() or target.is_symlink():
            raise ValueError("SDK directory appeared during verification")
        sdk.rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--public-key", type=Path)
    parser.add_argument("--signature", type=Path)
    try:
        print(install(parser.parse_args()))
    except (ValueError, TypeError, KeyError, OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        parser.exit(1, f"larabind SDK: {error}\\n")
