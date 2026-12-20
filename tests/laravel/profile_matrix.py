"""Replay release engineering and compiler-free deployment for all eight modes."""
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/bindings"))
from wizard import scaffold

php = shutil.which("php")
tool = ROOT / "tools/bindings/larabind.py"
with tempfile.TemporaryDirectory(dir=ROOT / "target") as tmp:
    root = Path(tmp)
    for name in ["config", "storage/logs", "bootstrap/cache", "bin"]:
        (root / name).mkdir(parents=True)
    (root / "bin/python3").symlink_to(sys.executable)
    (root / "composer.json").write_text(json.dumps({"autoload": {"psr-4": {"App\\": "app/"}}}))
    sdk = root / "sdk.tar.gz"
    subprocess.run([sys.executable, ROOT / "tools/package_sdk.py", sdk], check=True)
    ini = root / "php.ini"
    ini.touch()
    env = os.environ | {"PATH": str(root / "bin"), "PHP_INI_SCAN_DIR": str(root / "bin")}
    for rust, go in itertools.product(["official", "plain", "off"], repeat=2):
        modes = {k: v for k, v in dict(rust=rust, go=go).items() if v != "off"}
        if not modes:
            continue
        folder = root / f"{rust}-{go}"
        folder.mkdir()
        scaffold(folder, dict(modes=modes, project="project.json", output="build", release=True,
                              extension=str(ROOT / "target/interop/larabind.so")))
        bundle = Path(subprocess.check_output([sys.executable, tool, "setup", folder / "setup.json"], text=True).strip())
        subprocess.run([php, "-r", """
            $pair = sodium_crypto_sign_keypair();
            file_put_contents("test.pub", sodium_crypto_sign_publickey($pair));
            foreach (["sdk", "bundle"] as $i => $name) {
                file_put_contents("$name.sig", sodium_crypto_sign_detached(file_get_contents($argv[$i+1]),
                    sodium_crypto_sign_secretkey($pair)));
            }""", sdk, bundle / "bundle.json"], cwd=root, check=True)
        descriptor = root / "stage.json"
        descriptor.write_text(json.dumps(dict(sdk=sdk.name, sdk_sha256=hashlib.sha256(sdk.read_bytes()).hexdigest(),
            sdk_signature="sdk.sig", bundle=str(bundle), bundle_sha256=bundle.name, bundle_signature="bundle.sig",
            public_key="test.pub", destination=".larabind")))
        subprocess.run([sys.executable, ROOT / "tools/package_profile.py", descriptor, root / "releases"], check=True)
        for step, marker in [('setup', 'Configured'), ('call', f'verified {rust}-{go}')]:
            result = subprocess.run([php, "-c", ini, Path(__file__).with_suffix(".php"), root, step, rust, go],
                                    env=env, cwd=root, text=True, capture_output=True, timeout=90)
            if result.returncode or marker not in result.stdout:
                raise RuntimeError(result.stdout + result.stderr)
        print(marker, flush=True)
