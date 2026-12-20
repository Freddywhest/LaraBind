"""Use only a new disposable SQLite database for each independent native ORM run."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[3]
for flag in (f"extension={root}/target/interop/larabind.so", "ffi.enable=1"):
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "models.sqlite"
        database.touch()
        result = subprocess.run(["php", "-d", flag, Path(__file__).with_name("check.php")],
                                env=os.environ | {"LARABIND_TEST_DB": str(database)},
                                capture_output=True, text=True, timeout=60)
        if result.returncode or result.stdout.strip() != "Native ORM persistence passed":
            raise RuntimeError(f"{flag} exited {result.returncode}: {result.stdout}{result.stderr}")
        print(flag, result.stdout.strip())
