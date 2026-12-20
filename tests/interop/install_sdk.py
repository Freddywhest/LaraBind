"""Exercise SDK installation without a compiler on PATH."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
php = shutil.which("php")
with tempfile.TemporaryDirectory(prefix="sdk verify ") as directory:
    root = Path(directory)
    archive = root / "sdk.tar.gz"
    subprocess.run([sys.executable, ROOT / "tools/package_sdk.py", archive, *sys.argv[1:]], check=True)
    target = root / "installed"
    key = root / "key"
    sig = root / "signature"
    subprocess.run([php, "-r", """
        $pair = sodium_crypto_sign_keypair();
        file_put_contents($argv[1], sodium_crypto_sign_publickey($pair));
        file_put_contents($argv[2], sodium_crypto_sign_detached(
            file_get_contents($argv[3]), sodium_crypto_sign_secretkey($pair)));
    """, key, sig, archive], check=True)
    signed = ["--public-key", key, "--signature", sig]

    def deploy(path, error=None, extra=(), pin=None):
        cmd = [sys.executable, ROOT / "tools/bindings/install_sdk.py", path,
               "--sha256", pin or hashlib.sha256(path.read_bytes()).hexdigest(), "--output", target, *extra]
        result = subprocess.run(cmd, env=os.environ | {"PATH": "", "PHP": php}, text=True, capture_output=True)
        if error is None:
            if result.returncode or not (target / "lib/larabind.so").is_file():
                raise RuntimeError(result.stderr)
        elif not result.returncode or error not in result.stderr:
            raise RuntimeError(f"expected {error}: {result.stderr}")

    deploy(archive, "digest mismatch", pin="0" * 64)
    with tarfile.open(archive) as src:
        src.extractall(root, filter="data")
    index = root / "larabind/sdk.json"
    original = json.loads(index.read_bytes())
    modified = root / "modified.tar.gz"
    for patch, error in [({"php_api": "0"}, "incompatible PHP"), ({"zts": not original["zts"]}, "incompatible PHP"),
                         ({"machine": "other"}, "incompatible SDK"), ({"files": {}}, "invalid SDK inventory")]:
        index.write_text(json.dumps(original | patch))
        with tarfile.open(modified, "w:gz") as dest:
            dest.add(root / "larabind", arcname="larabind")
        deploy(modified, error)
    deploy(modified, "signature verification failed", signed)
    with tarfile.open(modified, "w:gz") as dest:
        link = tarfile.TarInfo("larabind/invalid")
        link.type = tarfile.SYMTYPE
        link.linkname = "../outside"
        dest.addfile(link)
    deploy(modified, "invalid or oversized")
    if target.exists():
        raise RuntimeError("activated failed SDK")
    deploy(archive, extra=signed)
    deploy(archive, "new SDK directory")
    print("Signed, compiler-free SDK install and negative checks passed")
