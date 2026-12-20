import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from generation import ROOT, TARGET, TOOL


class Maintenance(unittest.TestCase):
    def test_rust_pin_and_repair(self):
        sys.path.insert(0, str(TOOL.parent))
        try:
            from dependencies import rust_project
            from setup import check_rust
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            manifest = root / "Cargo.toml"
            manifest.write_text('[workspace]\n[package]\nname="existing"\nversion="0.1.0"\nedition="2024"\n'
                                '[lib]\npath="lib.rs"\ncrate-type=["cdylib"]\n')
            (root / "lib.rs").write_text('pub fn probe() -> bool { true }')
            rust_project(manifest, "official", "install")
            self.assertEqual(check_rust(manifest)["version"], "0.3.0")
            manifest.write_text(manifest.read_text().replace("=0.3.0", "=0.2.0"))
            with self.assertRaisesRegex(ValueError, "conflicting"):
                rust_project(manifest, "official", "repair")
            rust_project(manifest, "official", "update")
            self.assertEqual(check_rust(manifest)["version"], "0.3.0")

    def test_explicit_direct_dependencies(self):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as tmp:
            app = Path(tmp) / "plain"
            subprocess.run([sys.executable, TOOL, "init", app, "--rust", "plain", "--go", "plain",
                            "--yes", "--extension", ROOT / "target/interop/larabind.so"], check=True)
            setup = app / "setup.json"
            config = json.loads(setup.read_text())
            rust = app / config["rust_manifest"]
            go = app / config["go_module"] / "go.mod"
            pointer = app / config["output"] / "current.json"
            paths = [rust, rust.with_name("Cargo.lock"), go, go.with_name("go.sum"), pointer]

            def state():
                return [p.read_bytes() if p.exists() else None for p in paths]

            def change(action, lang, name, version=None, success=True):
                before = state()
                args = [sys.executable, TOOL, action, setup, "--language", lang, "--package", name, "--yes"]
                if version:
                    args.extend(["--version", version])
                result = subprocess.run(args, capture_output=True, text=True)
                if success:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(Path(result.stdout.strip()).name, json.loads(pointer.read_text())["build"])
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(before, state())
                return result.stderr

            change("remove", "rust", "larabind-rust-adapter", success=False)
            change("remove", "go", "larabind.local/go-adapter", success=False)
            change("add", "go", "../remote", "v1.0.0", False)
            change("add", "rust", "itoa", "latest", False)
            change("add", "rust", "itoa", "1.0.19")
            self.assertIn("=1.0.19", rust.read_text())
            change("add", "rust", "itoa", "1.0.19", False)
            change("add", "go", "github.com/google/uuid", "v1.6.0")
            self.assertIn("github.com/google/uuid v1.6.0", go.read_text())
            source = rust.parent / "lib.rs"
            original = source.read_bytes()
            source.write_bytes(original + b"\nfn broken() { missing_call(); }\n")
            self.assertIn("missing_call", change("remove", "rust", "itoa", success=False))
            source.write_bytes(original)
            change("remove", "go", "github.com/google/uuid")
            change("remove", "rust", "itoa")
            self.assertNotIn("github.com/google/uuid", go.read_text())
            self.assertNotIn("itoa", rust.read_text())

    def test_existing_application(self):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as tmp:
            app = Path(tmp)
            rust = app / "rust"
            rust.mkdir()
            go = app / "go"
            (go / "app").mkdir(parents=True)
            cargo = rust / "Cargo.toml"
            cargo.write_text('[workspace]\n[package]\nname="existing"\nversion="0.1.0"\nedition="2024"\n'
                             '[lib]\npath="lib.rs"\ncrate-type=["cdylib"]\n')
            (rust / "lib.rs").write_text('pub fn number() -> i64 { 5 }\n'
                                          'mod generated { include!(env!("LARABIND_RUST_EXPORTS")); }\n')
            module = go / "go.mod"
            module.write_text("module example.local/existing\n\ngo 1.27\n")
            source = go / "app/service.go"
            source.write_text('package app\nimport "go.laravel.com/str"\nfunc Slug(s string) string { return str.Slug(s) }\n')
            (app / "project.json").write_text(json.dumps({
                "go": ["go/app"], "rust": [{"crate":"app", "path":"rust/lib.rs"}]}))
            setup = app / "setup.json"
            setup.write_text(json.dumps({
                "project":"project.json", "output":"out", "rust_manifest":"rust/Cargo.toml",
                "go_module":"go", "extension":str(ROOT / "target/interop/larabind.so"),
                "modes":{"rust":"plain", "go":"official"}}))

            def invoke(action, success=True, confirm=True):
                args = [sys.executable, TOOL, action, setup]
                result = subprocess.run(args + (["--yes"] if confirm else []), text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return result.stdout if success else result.stderr

            self.assertIn("--yes", invoke("install", False, False))
            initial = invoke("install")
            self.assertTrue(Path(initial.strip()).is_dir())
            self.assertEqual(json.loads(invoke("doctor"))["go"]["version"], "v0.3.0")
            (rust / "Cargo.lock").unlink()
            (go / "go.sum").unlink()
            invoke("repair")
            self.assertTrue((rust / "Cargo.lock").is_file())
            self.assertTrue((go / "go.sum").is_file())
            pointer = app / "out/current.json"
            module.write_text(module.read_text().replace("go.laravel.com v0.3.0", "go.laravel.com v0.2.0"))
            tracked = [cargo, module, rust / "Cargo.lock", go / "go.sum", pointer]
            snapshot = [p.read_bytes() for p in tracked]
            self.assertIn("conflicting", invoke("repair", False))
            self.assertEqual(snapshot, [p.read_bytes() for p in tracked])
            original = source.read_text()
            source.write_text(original + 'func Broken() int64 { return missing }\n')
            self.assertIn("missing", invoke("update", False))
            self.assertEqual(snapshot, [p.read_bytes() for p in tracked])
            source.write_text(original)
            invoke("update")
            self.assertIn("go.laravel.com v0.3.0", module.read_text())


if __name__ == "__main__":
    unittest.main()
