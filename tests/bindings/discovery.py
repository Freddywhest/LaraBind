import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools/bindings/larabind.py"
FIXTURE = Path(__file__).resolve().parent / "fixture"


def run(config, **env):
    return subprocess.run(
        ["python3", str(TOOL), "discover", str(config)],
        env=os.environ | env, capture_output=True, check=False, text=True,
    )


class Discovery(unittest.TestCase):
    def test_discovery_is_deterministic_and_excludes_ineligible_symbols(self):
        first = run(FIXTURE / "project.json")
        self.assertEqual(first.returncode, 0, first.stderr)
        with tempfile.TemporaryDirectory() as temp:
            clone = Path(temp) / "other checkout"
            shutil.copytree(FIXTURE, clone)
            second = run(clone / "project.json")
        self.assertEqual(first.stdout, second.stdout)
        data = json.loads(first.stdout)
        # Captured from the pre-recursive scanner at 571401b. Existing IDs must stay stable.
        self.assertEqual(data["manifest"]["sha256"], "9c4a2c28ba8720eee80d2a45c8315c88140f5bf68ff993203e38c8cabfb88f6c")
        symbols = {item["symbol"] for item in data["manifest"]["exports"]}
        self.assertEqual(symbols, {
            "Demo\\Add", "Demo\\Decorate", "Demo\\Done", "Demo\\Fails", "GlobalFlag", "checked", "Checked", "validate", "Validate", "Demo\\TextList", "text_list", "TextList", "Demo\\MathService::Optional", "Demo\\MathService::Reverse", "Demo\\MathService::Instance", "Demo\\MathService::Reset",
            "Demo\\MaybeText", "maybe_text", "MaybeText",
            "Demo\\TextMap", "text_map", "TextMap",
            "add", "flip", "echo_bytes", "nested::unit", "optional", "reverse",
            "Add", "Ratio", "Echo", "Decorate", "Done", "Optional", "Reverse",
        })
        reasons = {item["export"] for item in data["diagnostics"]}
        self.assertEqual(reasons, {
            "go:larabind.local/binding-fixture/app:Unsupported", "php:Demo\\Defaulted",
            "php:Demo\\Unsupported", "rust:demo:conditional", "rust:demo:unsupported",
        })

    def test_editor_report_and_strict_gate(self):
        command = ["python3", TOOL, "discover", FIXTURE / "project.json"]
        strict = subprocess.run([*command, "--strict", "--sarif"], capture_output=True)
        self.assertEqual(strict.returncode, 1, strict.stderr)
        self.assertEqual(strict.stdout, subprocess.check_output([*command, "--sarif"]))
        report = json.loads(strict.stdout)
        self.assertEqual(report["version"], "2.1.0")
        warnings = report["runs"][0]["results"]
        diagnostics = json.loads(subprocess.check_output(command))["diagnostics"]
        self.assertEqual(len(warnings), len(diagnostics))
        for item, warning in zip(diagnostics, warnings):
            self.assertEqual(warning["ruleId"], "LB001")
            self.assertIn(item["reason"], warning["message"]["text"])
            location = warning["locations"][0]
            self.assertEqual(location["logicalLocations"][0]["fullyQualifiedName"], item["export"])
            self.assertEqual("physicalLocation" in location, not item["export"].startswith("go:"))
        with tempfile.TemporaryDirectory() as temp:
            clean = Path(temp) / "project.json"
            clean.write_text("{}")
            result = subprocess.check_output(["python3", TOOL, "discover", clean, "--sarif", "--strict"])
            self.assertEqual(json.loads(result)["runs"][0]["results"], [])

    def test_go_discovery_respects_target_build_constraints(self):
        result = run(FIXTURE / "project.json", GOOS="windows")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"symbol":"WindowsOnly"', result.stdout)

    def test_rust_file_module_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project.json"
            project.write_text('{"rust":[{"crate":"demo","path":"src/lib.rs"}]}')
            src = root / "src"
            src.mkdir()
            entry = src / "lib.rs"
            entry.write_text('mod private; #[larabind::ignore] pub mod ignored; '
                             '#[path="../other.rs"] pub mod custom; pub mod api { pub mod units; }')
            (src / "api").mkdir()
            units = src / "api/units.rs"
            units.write_text("pub fn convert(value: i32) -> i32 { value }")
            result = run(project)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual([e["symbol"] for e in data["manifest"]["exports"]], ["api::units::convert"])
            self.assertEqual([d["export"] for d in data["diagnostics"]], ["rust:demo:custom"])
            units.unlink()
            self.assertIn("missing Rust module", run(project).stderr)
            outside = root / "other.rs"
            outside.write_text("pub fn unselected() {}")
            units.symlink_to(outside)
            self.assertIn("regular Rust source", run(project).stderr)
            units.unlink()
            (src / "api").rmdir()
            (src / "api").symlink_to(root, target_is_directory=True)
            self.assertIn("symlinked Rust module", run(project).stderr)

    def test_duplicate_aliases_and_invalid_source_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            shutil.copytree(FIXTURE, project, dirs_exist_ok=True)
            (project / "service.php").write_text(
                "<?php namespace Foo; function Bar_Baz(): int { return 1; } "
                "namespace Foo_Bar; function Baz(): int { return 1; }"
            )
            result = run(project / "project.json")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("collision", result.stderr)
            (project / "service.php").write_text("<?php function broken( {")
            self.assertNotEqual(run(project / "project.json").returncode, 0)

    def test_discovery_does_not_execute_php(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            (project / "project.json").write_text('{"php":["app.php"]}')
            (project / "app.php").write_text(
                "<?php throw new Exception('do not execute source'); function Add(int $x): int { return $x; }"
            )
            result = run(project / "project.json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"symbol":"Add"', result.stdout)


if __name__ == "__main__":
    unittest.main()
