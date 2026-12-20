import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from generation import PHP, ROOT, SUFFIX, TARGET, TOOL, command


class Setup(unittest.TestCase):
    def test_setup_builds_plain_official_and_mixed_and_preserves_last_good(self):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as directory:
            project = Path(directory)
            fixtures = ROOT / "tests/feasibility/laravel"
            rust = project / "rust"
            rust.mkdir()
            manifest = rust / "Cargo.toml"
            manifest.write_text((fixtures / "rust/Cargo.toml").read_text().replace(
                "../../../../adapters/rust", str(ROOT / "adapters/rust")))
            shutil.copyfile(fixtures / "rust/Cargo.lock", rust / "Cargo.lock")
            (rust / "src").mkdir()
            (rust / "src/lib.rs").write_text(
                'use laravel::str::Str;\n'
                'pub fn slug(input: String) -> String { input.slug() }\n'
                'mod exports { include!(env!("LARABIND_RUST_EXPORTS")); }\n'
            )
            go = project / "go"
            go.mkdir()
            for name in ("go.mod", "go.sum"):
                shutil.copyfile(fixtures / "go" / name, go / name)
            with (go / "go.mod").open("a") as file:
                file.write("\nrequire larabind.local/go-adapter v0.0.0\n")
                file.write(f'replace larabind.local/go-adapter => {json.dumps(str(ROOT / "adapters/go"))}\n')
            (go / "app").mkdir()
            official_go = (
                'package app\nimport "go.laravel.com/str"\n'
                'func Slug(input string) string { return str.Slug(input) }\n'
            )
            plain_go = ('package app\nimport "strings"\n'
                        'func Slug(input string) string { return strings.ReplaceAll(strings.ToLower(input), " ", "-") }\n')
            config = project / "project.json"
            setup = project / "setup.json"
            output = project / "out"
            extension = ROOT / "target/interop/larabind.so"
            base = {"project": "project.json", "output": "out"}
            rust_sources = [{"crate": "demo", "path": "rust/src/lib.rs"}]
            go_sources = ["go/app"]
            for invalid in (None, False, 0, 1, 65, 2.5, "4"):
                setup.write_text(json.dumps({**base, "modes": {"rust": "plain", "go": "plain"},
                                             "worker_budget": invalid}))
                failed = subprocess.run(["python3", TOOL, "setup", setup], capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("worker_budget", failed.stderr)
            scenarios = [
                ({"go": "plain"}, False),
                ({"rust": "official"}, True),
                ({"go": "official"}, False),
                ({"rust": "official", "go": "plain"}, False),
                ({"rust": "official", "go": "official"}, True),
            ]
            for modes, ffi in scenarios:
                with self.subTest(modes=modes, ffi=ffi):
                    native_sources = {}
                    settings = {**base, "modes": modes, "worker_budget": 32 * len(modes)}
                    if "go" in modes:
                        native_sources["go"] = go_sources
                        settings["go_module"] = "go"
                    if "rust" in modes:
                        native_sources["rust"] = rust_sources
                        settings["rust_manifest"] = "rust/Cargo.toml"
                    if ffi:
                        settings.update(ffi_header=str(ROOT / "target/interop/host.ffi.h"),
                                        ffi_library=str(ROOT / f"target/interop/host.{SUFFIX}"))
                    else:
                        settings["extension"] = str(extension)
                    (go / "app/service.go").write_text(official_go if modes.get("go") == "official" else plain_go)
                    config.write_text(json.dumps(native_sources))
                    setup.write_text(json.dumps(settings))
                    bundle = Path(command(["python3", TOOL, "setup", setup]).strip())
                    build = json.loads((bundle / "build.json").read_text())
                    self.assertEqual(build["worker_limits"], {role: 32 for role in modes})
                    metadata = build["setup"]
                    self.assertEqual({role: value["mode"] for role, value in metadata.items()}, modes)
                    self.assertEqual(json.loads((output / "current.json").read_text())["build"], bundle.name)
                    if modes.get("go") == "official":
                        self.assertEqual(metadata["go"]["version"], "v0.3.0")
                    if modes.get("rust") == "official":
                        self.assertEqual(metadata["rust"]["version"], "0.3.0")
                    replay = Path(__file__).with_name("setup_runtime.php")
                    flags = [] if ffi else ["-d", f"extension={extension}"]
                    command([PHP, *flags, replay, "ffi" if ffi else "extension", bundle, *modes])
            previous = (output / "current.json").read_bytes()
            (go / "go.sum").write_text("")
            failed = subprocess.run(["python3", TOOL, "setup", setup], capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("official Go mode requires", failed.stderr)
            self.assertEqual((output / "current.json").read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
