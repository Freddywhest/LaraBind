import os
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from generation import FIXTURE, PHP, ROOT, SUFFIX, TARGET, command, generate, go_modules, rust_module

sys.path.insert(0, str(ROOT / "tools/bindings"))
from bundle import write_index
from larabind import canonical


class Manifest(unittest.TestCase):
    def test_both_backends_validate_provider_role_bundle_integrity_and_php_signature(self):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as folder:
            root = Path(folder)
            generated = generate(FIXTURE / "project.json", root / "output")
            rust = rust_module(root / "rust", "manifest-rust",
                               (FIXTURE / "rust/lib.rs").read_text() + "\nmod exports;\n",
                               "exports.rs", generated / "rust/exports.rs")
            go, _ = go_modules(root / "go", generated)
            installed = root / "valid"
            installed.mkdir()
            shutil.copytree(generated / "php", installed / "php")
            shutil.copyfile(generated / "manifest.json", installed / "manifest.json")
            (installed / "native").mkdir()
            providers = {"rust": f"native/rust.{SUFFIX}", "go": f"native/go.{SUFFIX}"}
            shutil.copyfile(rust, installed / providers["rust"])
            shutil.copyfile(go, installed / providers["go"])
            write_index(installed, providers, canonical)
            altered_php = root / "service.php"
            altered_php.write_text((FIXTURE / "service.php").read_text().replace(
                "function Add(int $left, int $right): int", "function Add(int $left, int $right): float"))
            method = root / "method.php"
            method.write_text((FIXTURE / "service.php").read_text().replace(
                "public function Instance", "public static function Instance"))
            ignored = root / "ignored.php"
            ignored.write_text((FIXTURE / "service.php").read_text().replace(
                "public function Instance", r"#[\LaraBind\Attributes\Ignore] public function Instance"))
            cases = {"php-ignored": installed, "php-method": installed, "good": installed, "pin": installed, "native-retry": installed, "php-signature": installed}
            for name in ("tampered", "wrong-role", "manifest", "signature", "missing-provider", "bad-receiver", "unsafe-code"):
                cases[name] = root / name
                shutil.copytree(installed, cases[name])
            with (cases["tampered"] / providers["go"]).open("ab") as corrupted:
                corrupted.write(b"fixture amendment")
            shutil.copyfile(rust, cases["wrong-role"] / providers["go"])
            write_index(cases["wrong-role"], providers, canonical)
            schema = cases["manifest"] / "manifest.json"
            bad_manifest = json.loads(schema.read_text())
            bad_manifest["exports"][0]["signature_sha256"] = hashlib.sha256(b"changed").hexdigest()
            schema.write_bytes(canonical(bad_manifest))
            write_index(cases["manifest"], providers, canonical)
            bad_manifest.pop("sha256")
            bad_manifest["sha256"] = hashlib.sha256(canonical(bad_manifest)).hexdigest()
            (cases["signature"] / "manifest.json").write_bytes(canonical(bad_manifest))
            write_index(cases["signature"], providers, canonical)
            write_index(cases["missing-provider"], {"rust": providers["rust"]}, canonical)
            schema = cases["bad-receiver"] / "manifest.json"
            invalid = json.loads(schema.read_text())
            invalid.pop("sha256")
            next(e for e in invalid["exports"] if e["language"] == "go")["receiver"] = "borrow"
            invalid["sha256"] = hashlib.sha256(canonical(invalid)).hexdigest()
            schema.write_bytes(canonical(invalid))
            write_index(cases["bad-receiver"], providers, canonical)
            schema = cases["unsafe-code"] / "manifest.json"
            invalid = json.loads(schema.read_bytes())
            del invalid["sha256"]
            invalid["error_codes"] = {"rust:demo:checked": "private data"}
            invalid["sha256"] = hashlib.sha256(canonical(invalid)).hexdigest()
            schema.write_bytes(canonical(invalid))
            write_index(cases["unsafe-code"], providers, canonical)
            for backend in ("extension", "ffi"):
                flags = ["-d", f"extension={ROOT / 'target/interop/larabind.so'}"] if backend == "extension" else []
                if os.getenv("LARABIND_TEST_CONTAINER") == "1":
                    message = command([PHP, *flags, ROOT / "tests/laravel/services.php", backend, installed])
                    self.assertIn("scoped services passed", message)
                for scenario, location in cases.items():
                    with self.subTest(backend=backend, scenario=scenario):
                        bootstrap = {"php-signature": [altered_php], "php-method": [method], "php-ignored": [ignored]}.get(scenario, [])
                        message = command([PHP, *flags, ROOT / "tests/bindings/manifest.php", backend, location, scenario, *bootstrap])
                        self.assertIn("verified bundle" if scenario == "good" else "rejected", message)


if __name__ == "__main__":
    unittest.main()
