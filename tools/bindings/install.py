"""Install a pinned precompiled application bundle without running compilers."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

from build import activate, output_lock, verify_bundle
from bundle import file_digest
from larabind import canonical, validate_backend


def authenticate(index, args):
    if hashlib.sha256(index).hexdigest() != args.sha256:
        raise ValueError("bundle digest mismatch")
    if args.public_key is None and args.signature is None:
        return
    if args.public_key is None or args.signature is None:
        raise ValueError("supply both --public-key and --signature")
    key = args.public_key.read_bytes()
    signature = args.signature.read_bytes()
    if len(key) != 32 or len(signature) != 64:
        raise ValueError("invalid Ed25519 public key or signature length")
    verify = """
        $data = stream_get_contents(STDIN);
        if (sodium_crypto_sign_verify_detached(substr($data, 32, 64),
                substr($data, 96), substr($data, 0, 32))) echo 'verified';
    """
    result = subprocess.run([os.environ.get("PHP", "php"), "-r", verify],
                            input=key + signature + index, capture_output=True, timeout=10)
    if result.returncode or result.stdout != b"verified":
        raise ValueError("bundle signature verification failed (requires PHP sodium)")


def install(args):
    validate_backend(args)
    source = args.bundle.resolve(strict=True)
    index = (source / "bundle.json").read_bytes()
    authenticate(index, args)
    files = json.loads(index)["files"]
    if "build.json" not in files:
        raise ValueError("missing target metadata")
    destination = args.output.resolve()
    with output_lock(destination), tempfile.TemporaryDirectory(dir=destination) as directory:
        stage = Path(directory) / "bundle"
        stage.mkdir()
        (stage / "bundle.json").write_bytes(index)
        for name, digest in files.items():
            path = source / name
            if (name == "bundle.json" or str(Path(name)) != name or Path(name).is_absolute()
                    or ".." in Path(name).parts or path.resolve(strict=True) != path or not path.is_file()):
                raise ValueError("unsafe bundle path")
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            if file_digest(target) != digest:
                raise ValueError(f"artifact digest mismatch for {name}")
        metadata = json.loads((stage / "build.json").read_bytes())
        if metadata.get("profile") != "release":
            raise ValueError("installation requires a release build")
        if metadata.get("platform") != platform.system() or metadata.get("machine") != platform.machine():
            raise ValueError("incompatible build target")
        manifest = json.loads((stage / "manifest.json").read_bytes())
        published = destination / args.sha256
        if published.is_symlink():
            raise ValueError("unsafe installation directory")
        if not published.exists():
            stage.rename(published)
        verify_bundle(published, args, args.sha256)
        activate(published, manifest["sha256"], canonical)
        return published


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--public-key", type=Path, help="trusted raw Ed25519 public key")
    parser.add_argument("--signature", type=Path, help="detached Ed25519 signature of bundle.json")
    parser.add_argument("--output", required=True, type=Path)
    for option in ("extension", "ffi-library", "ffi-header", "php-bootstrap"):
        parser.add_argument("--" + option, type=Path)
    try:
        print(install(parser.parse_args()))
    except (OSError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"larabind install: {error}\\n")
