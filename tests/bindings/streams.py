import json
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = ["python3", ROOT / "tools/bindings/larabind.py", "streams"]


class Streams(unittest.TestCase):
    def test_generated_consumers(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "Streams.php"
            output.write_bytes(subprocess.check_output(CLI + [HERE / "streams.json"]))
            for flag in (f"extension={ROOT}/target/interop/larabind.so", "ffi.enable=1"):
                result = subprocess.check_output(["php", "-d", flag, HERE / "streams.php", output])
                self.assertEqual(result, b"Generated streams passed\n")

    def test_invalid_contracts(self):
        first = json.loads((HERE / "streams.json").read_text())[0]
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "contracts.json"
            for bad in ([], [first, first], "bad", *(
                [first | patch] for patch in ({"open": False}, {"open": 2**63}, {"close": 201},
                                              {"params": ["handle"]}, {"name": "x(){}"}))):
                config.write_text(json.dumps(bad))
                result = subprocess.run(CLI + [config], capture_output=True)
                self.assertEqual(result.returncode, 1)
                self.assertFalse(result.stdout)
                self.assertIn(b"larabind:", result.stderr)


if __name__ == "__main__":
    unittest.main()
