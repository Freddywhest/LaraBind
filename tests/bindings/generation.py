import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from discovery import FIXTURE, ROOT, TOOL

GO = os.environ.get("GO", "go")
CARGO = os.environ.get("CARGO", "cargo")
PHP = os.environ.get("PHP", "php")
TARGET = ROOT / "target/bindings"
CLIENTS = Path(__file__).resolve().parent / "clients"
SUFFIX = "dylib" if sys.platform == "darwin" else "so"


def command(args, cwd=ROOT, **env):
    result = subprocess.run(args, cwd=cwd, env=os.environ | env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, args, result.stdout, result.stderr) \
            from RuntimeError(f"{args[0]} failed:\n{result.stderr[-4000:]}")
    sys.stderr.write(result.stderr)
    return result.stdout


def generate(config, output):
    return Path(command(["python3", TOOL, "generate", config, "--output", output]).strip())


def rust_module(root, name, main, generated_name, generated):
    src = root / "src"
    src.mkdir(parents=True)
    adapter = ROOT / "adapters/rust"
    attrs = ROOT / "adapters/rust-attributes"
    attributes = (
        f'larabind = {{ package = "larabind-attributes", path = {json.dumps(str(attrs))} }}\n'
        if "larabind::ignore" in main else ""
    )
    (root / "Cargo.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2024"\n'
        '[lib]\ncrate-type = ["cdylib"]\n[workspace]\n[features]\ntest-only = []\n[dependencies]\n'
        f'larabind-rust-adapter = {{ path = {json.dumps(str(adapter))} }}\n'
        + attributes
    )
    (src / "lib.rs").write_text(main)
    shutil.copyfile(generated, src / generated_name)
    target = TARGET / "rust-build"
    command([CARGO, "build", "--offline"], cwd=root, CARGO_TARGET_DIR=str(target))
    return target / f"debug/lib{name.replace('-', '_')}.{SUFFIX}"


def go_modules(root, generated):
    shutil.copytree(FIXTURE / "go", root)
    with (root / "go.mod").open("a") as file:
        file.write("\nrequire larabind.local/go-adapter v0.0.0\n")
        file.write(f'replace larabind.local/go-adapter => {json.dumps(str(ROOT / "adapters/go"))}\n')
    shutil.copytree(generated / "go", root / "generated")
    client = root / "client"
    client.mkdir()
    for source, dest in [
        (generated / "go/bridge.go", "bridge.go"), (generated / "go/bridge.h", "bridge.h"),
        (CLIENTS / "go.go", "client.go"), (CLIENTS / "go.c", "exports.c"),
    ]:
        shutil.copyfile(source, client / dest)
    flags = shlex.join(["-I" + str(ROOT / path) for path in ("include", "adapters/go")])
    outputs = []
    for package in ("generated", "client"):
        artifact = root / f"{package}.{SUFFIX}"
        command([GO, "build", "-mod=readonly", "-buildmode=c-shared", "-o", artifact, f"./{package}"],
                cwd=root, CGO_CFLAGS=flags, CGO_ENABLED="1", GOTOOLCHAIN="local")
        outputs.append(artifact)
    return outputs


class Generation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TARGET.mkdir(parents=True, exist_ok=True)

    def test_generation_is_deterministic_and_keeps_last_good_manifest(self):
        with tempfile.TemporaryDirectory(dir=TARGET) as folder:
            root = Path(folder)
            project = root / "second checkout"
            shutil.copytree(FIXTURE, project)
            original = generate(FIXTURE / "project.json", root / "a")
            copied = generate(project / "project.json", root / "b")
            self.assertEqual(original.name, copied.name)
            output = root / "b/current.json"
            previous = output.read_bytes()
            first = json.loads((copied / "manifest.json").read_text())["exports"]
            php = project / "service.php"
            php.write_text(php.read_text().replace(
                "function Add(int $left, int $right): int", "function Add(int $left, int $right): float"))
            changed = generate(project / "project.json", root / "b")
            second = json.loads((changed / "manifest.json").read_text())["exports"]
            def add(exports):
                return next(item["id"] for item in exports if item["name"] == "php:Demo\\Add")
            self.assertNotEqual(add(first), add(second))
            published = output.read_bytes()
            self.assertNotEqual(previous, published)
            php.write_text("<?php function invalid( {")
            with self.assertRaises(subprocess.CalledProcessError):
                generate(project / "project.json", root / "b")
            self.assertEqual(published, output.read_bytes())

    def test_build_and_invoke_all_six_directions(self):
        with tempfile.TemporaryDirectory(dir=TARGET) as folder:
            root = Path(folder)
            project = root / "fixture"
            shutil.copytree(FIXTURE, project)
            config = project / "project.json"
            data = json.loads(config.read_text())
            for invalid in [{"rust:demo:add": "ADD"}, {"rust:demo:checked": "unsafe input"}]:
                config.write_text(json.dumps(data | {"error_codes": invalid}))
                with self.assertRaises(subprocess.CalledProcessError):
                    generate(config, root / "output")
            config.write_text(json.dumps(data | {"error_codes": {
                "rust:demo:checked": "NEGATIVE_AMOUNT",
                "go:larabind.local/binding-fixture/app:Validate": "INVALID_FLAG"}}))
            generated = generate(config, root / "output")
            rust = rust_module(root / "rust", "generated-rust",
                               (FIXTURE / "rust/lib.rs").read_text() + '\nmod exports;\n',
                               "exports.rs", generated / "rust/exports.rs")
            rust_client = rust_module(root / "rust-client", "generated-rust-client",
                                      (CLIENTS / "rust.rs").read_text(),
                                      "imports.rs", generated / "rust/imports.rs")
            go, go_client = go_modules(root / "go", generated)
            for backend in ("extension", "ffi"):
                flags = ["-d", f"extension={ROOT / 'target/interop/larabind.so'}"] if backend == "extension" else []
                response = command([PHP, *flags, ROOT / "tests/bindings/runtime.php", backend, generated,
                                    rust, go, rust_client, go_client])
                self.assertIn("passed all six call directions", response)
                print(response.strip())


if __name__ == "__main__":
    unittest.main()
