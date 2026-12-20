"""Build the application used by the Laravel integration tests."""
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools/bindings/larabind.py"
EXT = ROOT / "target/interop/larabind.so"
TARGET = ROOT / "target/laravel"


def build():
    TARGET.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TARGET) as temp:
        project = Path(temp) / "app"
        subprocess.run([sys.executable, TOOL, "init", project, "--rust", "plain", "--go", "plain",
                        "--extension", EXT, "--yes"], check=True, stdout=subprocess.DEVNULL)
        with (project / "rust/lib.rs").open("a") as rust:
            rust.write((Path(__file__).parent / "service.rs").read_text())
        (project / "go/app/feature.go").write_text((Path(__file__).parent / "feature.go").read_text())
        (project / "go/app/parallel.go").write_text((Path(__file__).parent / "parallel.go").read_text())
        setup = project / "setup.json"
        data = json.loads(setup.read_text())
        data["worker_budget"] = 5
        data["output"] = str(TARGET / "application")
        setup.write_text(json.dumps(data))
        subprocess.run([sys.executable, TOOL, "setup", setup], check=True)


if __name__ == "__main__":
    build()
