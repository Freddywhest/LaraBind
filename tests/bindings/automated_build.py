import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from generation import CARGO, FIXTURE, PHP, ROOT, SUFFIX, TARGET, TOOL, command


class AutomatedBuild(unittest.TestCase):
    def test_compiles_verifies_and_keeps_last_good_on_failed_rebuild(self):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as folder:
            root = Path(folder)
            project = root / "application with spaces"
            shutil.copytree(FIXTURE, project)
            rust = project / "rust"
            manifest = rust / "Cargo.toml"
            manifest.write_text(
                '[package]\nname = "application"\nversion = "0.1.0"\nedition = "2024"\n'
                '[lib]\npath = "lib.rs"\ncrate-type = ["cdylib"]\n[workspace]\n[features]\ntest-only = []\n'
                '[dependencies]\n'
                f'larabind-rust-adapter = {{ path = {json.dumps(str(ROOT / "adapters/rust"))} }}\n'
                f'larabind = {{ package = "larabind-attributes", path = {json.dumps(str(ROOT / "adapters/rust-attributes"))} }}\n'
            )
            rust_source = rust / "lib.rs"
            (rust / "math.rs").write_text("pub mod rates;")
            (rust / "math/rates").mkdir(parents=True)
            (rust / "math/rates/mod.rs").write_text("pub fn fee(v: u16) -> u16 { v / 2 }")
            with rust_source.open("a") as stream:
                stream.write("\npub mod math;\n")
                stream.write('\nmod generated { include!(env!("LARABIND_RUST_EXPORTS")); }\n')
                stream.write('''
#[allow(dead_code)]
mod imports { include!(env!("LARABIND_RUST_IMPORTS")); }
pub fn contextual(call: &larabind_rust_adapter::Call<'_>, value: i64) -> Result<i64, String> {
    imports::php_Demo_Add(call, value, 1).map_err(|_| "failed".to_string())
}
''')
            command([CARGO, "generate-lockfile", "--offline"], cwd=rust)
            go_module = project / "go"
            with (go_module / "go.mod").open("a") as file:
                file.write("\nrequire larabind.local/go-adapter v0.0.0\n")
                file.write(f'replace larabind.local/go-adapter => {json.dumps(str(ROOT / "adapters/go"))}\n')

            (go_module / "app/scoped.go").write_text('''package app
import (
    api "larabind.local/go-adapter/binding"
    client "larabind.local/binding-fixture/imports"
)
var last api.Invoker
func Contextual(call api.Invoker, value int64) (int64, error) {
    if last != nil {
        if _, err := client.New(last).Rust_demo_contextual(value); err == nil { return -1, nil }
    }
    last = call
    done := make(chan error)
    go func() {
        _, err := client.New(call).Rust_demo_contextual(value)
        done <- err
    }()
    if <-done == nil { return -2, nil }
    return client.New(call).Rust_demo_contextual(value)
}
''')
            generated = command(["python3", TOOL, "generate", project / "project.json",
                                 "--output", root / "clients"]).strip()
            shutil.copytree(Path(generated) / "go/imports", go_module / "imports")
            out = root / "published"
            extension = ROOT / "target/interop/larabind.so"
            build = [
                "python3", TOOL, "build", project / "project.json", "--output", out,
                "--rust-manifest", manifest, "--go-module", go_module,
                "--php-bootstrap", project / "service.php",
            ]
            cli_extension = [*build, "--extension", extension, "--release"]
            host = ROOT / f"target/interop/host.{SUFFIX}"
            header = ROOT / "target/interop/host.ffi.h"
            cli_ffi = [*build, "--ffi-library", host, "--ffi-header", header]
            built = Path(command(cli_extension).strip())
            metadata = json.loads((built / "build.json").read_text())
            self.assertEqual(metadata["profile"], "release")
            pinned = json.loads((out / "current.json").read_text())
            self.assertEqual(pinned["build"], built.name)
            for backend in ("extension", "ffi"):
                flags = ["-d", f"extension={extension}"] if backend == "extension" else []
                response = command([PHP, *flags, ROOT / "tests/bindings/manifest.php", backend, built, "modules"])
                self.assertIn("accepted verified bundle", response)
            debug = Path(command(cli_ffi).strip())
            self.assertEqual(json.loads((debug / "build.json").read_text())["profile"], "debug")
            self.assertNotEqual(built, debug)
            pointer = out / "current.json"
            published = pointer.read_bytes()
            self.assertEqual(json.loads(published)["build"], debug.name)

            collision = rust / "math/rates.rs"
            collision.write_text("pub fn fee(v: u16) -> u16 { 0 }")
            ambiguous = subprocess.run(cli_ffi, capture_output=True, text=True)
            self.assertNotEqual(ambiguous.returncode, 0)
            self.assertIn("ambiguous Rust module", ambiguous.stderr)
            self.assertEqual(pointer.read_bytes(), published)
            collision.unlink()

            # A bootstrap incompatible with the scanned declaration must not
            # switch the active bundle, even if both native builds succeed.
            stale_php = root / "stale.php"
            stale_php.write_text((project / "service.php").read_text().replace(
                "function Add(int $left, int $right): int", "function Add(int $left, int $right): float"))
            stale = [stale_php if part == project / "service.php" else part for part in cli_ffi]
            rejected = subprocess.run(stale, capture_output=True, text=True, env=os.environ)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("PHP export signature does not match", rejected.stderr)
            self.assertEqual(pointer.read_bytes(), published)

            # A bootstrap can terminate PHP with a successful process exit.
            # Require the verification script itself to complete.
            stale_php.write_text("<?php exit(0);")
            exited = subprocess.run(stale, capture_output=True, text=True, env=os.environ)
            self.assertNotEqual(exited.returncode, 0)
            self.assertIn("PHP exited without completing bundle verification", exited.stderr)
            self.assertEqual(pointer.read_bytes(), published)

            # This still parses and discovers the same exports. Cargo rejects
            # the body, so publication must stop after discovery.
            rust_source.write_text(rust_source.read_text().replace("left + right", "missing_function(left, right)"))
            failed = subprocess.run(cli_extension, capture_output=True, text=True, env=os.environ)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("missing_function", failed.stderr)
            self.assertEqual(pointer.read_bytes(), published)
            self.assertFalse(list(go_module.glob("larabind_generated_*")))


if __name__ == "__main__":
    unittest.main()
