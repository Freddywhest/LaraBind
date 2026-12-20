from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory(dir=root / "target") as tmp:
    project = Path(tmp) / "artisans app"
    subprocess.run([sys.executable, root / "tools/bindings/larabind.py", "init", project, "--yes",
                    "--rust", "plain", "--extension", root / "target/interop/larabind.so"], check=True)
    output = subprocess.check_output(["php", Path(__file__).with_suffix(".php"), project / "setup.json"], text=True)
    if output.strip() != "Artisan setup passed":
        raise RuntimeError(output)
    print(output.strip())
