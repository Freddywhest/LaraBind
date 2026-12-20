import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from generation import ROOT, TARGET, TOOL, PHP, command


class Install(unittest.TestCase):
    def test_compiler_free_activation_and_rollback(self):
        TARGET.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as tmp:
            root = Path(tmp)
            app = root / "app"
            extension = ROOT / "target/interop/larabind.so"
            command([sys.executable, TOOL, "init", app, "--yes", "--rust", "plain", "--go", "plain",
                     "--extension", extension])
            config = app / "setup.json"
            config.write_text(json.dumps(json.loads(config.read_text()) | {"release": True}))
            output = root / "live"
            pointer = output / "current.json"

            def deploy(bundle, pin, success=True, extra=()):
                cmd = [sys.executable, TOOL.with_name("install.py"), bundle, "--sha256", pin,
                       "--output", output, "--extension", extension, *extra]
                result = subprocess.run(cmd, capture_output=True, text=True,
                                        env=os.environ | {"PATH": "", "PHP": shutil.which(PHP)})
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return result.stderr

            original = Path(command([sys.executable, TOOL, "setup", config]).strip())
            deploy(original, original.name)
            previous = pointer.read_bytes()
            key = root / "key"
            sig = root / "signature"
            subprocess.run([PHP, "-r", """
                $pair = sodium_crypto_sign_keypair();
                file_put_contents($argv[1], sodium_crypto_sign_publickey($pair));
                file_put_contents($argv[2], sodium_crypto_sign_detached(
                    file_get_contents($argv[3]), sodium_crypto_sign_secretkey($pair)));
            """, key, sig, original / "bundle.json"], check=True)
            signed = ["--public-key", key, "--signature", sig]
            deploy(original, original.name, extra=signed)
            self.assertIn("supply both", deploy(original, original.name, False, signed[:2]))
            valid = sig.read_bytes()
            sig.write_bytes(bytes([valid[0] ^ 1]) + valid[1:])
            self.assertIn("signature verification failed", deploy(original, original.name, False, signed))
            sig.write_bytes(valid)
            bad = root / "bad"
            shutil.copytree(original, bad)
            metadata = bad / "build.json"
            metadata.write_text(json.dumps(json.loads(metadata.read_text()) | {"machine": "invalid"}))
            index = bad / "bundle.json"
            data = json.loads(index.read_text())
            data["files"]["build.json"] = hashlib.sha256(metadata.read_bytes()).hexdigest()
            index.write_text(json.dumps(data))
            self.assertIn("incompatible build target", deploy(bad, hashlib.sha256(index.read_bytes()).hexdigest(), False))
            self.assertIn("digest mismatch", deploy(bad, original.name, False))
            self.assertEqual(previous, pointer.read_bytes())
            with (app / "rust/lib.rs").open("a") as source:
                source.write("\npub fn version() -> i64 { 2 }\n")
            second = Path(command([sys.executable, TOOL, "setup", config]).strip())
            self.assertIn("signature verification failed", deploy(second, second.name, False, signed))
            self.assertEqual(previous, pointer.read_bytes())
            deploy(second, second.name)
            self.assertNotEqual(previous, pointer.read_bytes())
            deploy(original, original.name)
            self.assertEqual(previous, pointer.read_bytes())


if __name__ == "__main__":
    unittest.main()
