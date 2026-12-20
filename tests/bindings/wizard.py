from pathlib import Path
import json
import subprocess
import tempfile
import unittest

from generation import ROOT, TOOL, TARGET, generate, FIXTURE


class Wizard(unittest.TestCase):
    def test_new_project_and_recovery(self):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as folder:
            destination = Path(folder) / "new app"
            cli = ["python3", TOOL, "init", destination, "--extension", ROOT / "target/interop/larabind.so"]
            cancelled = subprocess.run(cli, input="plain\nplain\nn\n", text=True, capture_output=True)
            self.assertIn("cancelled", cancelled.stderr)
            self.assertFalse(destination.exists())
            for modes in [("plain", "plain"), ("official", "official")]:
                with self.subTest(modes=modes):
                    cli[3] = Path(folder) / modes[0]
                    result = subprocess.run(cli + ["--yes", "--rust", modes[0], "--go", modes[1]],
                                            text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    bundle = Path(result.stdout.strip())
                    self.assertEqual(set(json.loads((bundle / "build.json").read_text())["setup"]), {"rust", "go"})
                    self.assertNotEqual(subprocess.run(cli, capture_output=True).returncode, 0)
                    self.assertTrue(bundle.is_dir())
            php = generate(FIXTURE / "project.json", Path(folder) / "hints") / "php/Bindings.php"
            self.assertIn("@param list<string> $p0", php.read_text())


if __name__ == "__main__":
    unittest.main()
