"""Offline notice evidence tests, independent of third-party package caches."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(dir=root / "target", prefix="notice test ") as temp:
    folder = Path(temp)
    rust, go, dep = [folder / name for name in ("rust", "go", "dep")]
    for path in (rust, go, dep):
        path.mkdir()
    (rust / "Cargo.toml").write_text('[workspace]\n[package]\nname="example"\nversion="1.0.0"\n'
                                     'license-file="terms.txt"\n[lib]\npath="lib.rs"\n')
    (rust / "lib.rs").touch()
    (rust / "terms.txt").write_bytes(b"fixture")
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=rust, check=True)
    (go / "go.mod").write_text('module example.org/demo\n\ngo 1.22\nrequire example.org/dep v1.0.0\n'
                               'replace example.org/dep => "../dep"\n')
    (go / "demo.go").write_text('package demo\nimport _ "example.org/dep"\n')
    (go / "NOTICE").symlink_to(rust / "terms.txt")
    (go / "LICENSE").touch()
    (dep / "go.mod").write_text("module example.org/dep\n\ngo 1.22\n")
    (dep / "lib.go").write_text("package dep\n")
    (dep / "LICENSE-MIT").write_bytes(b"fixture")
    command = [sys.executable, root / "tools/notice_inventory.py", rust, go]
    data = subprocess.check_output(command, text=True)
    assert str(folder) not in data and data == subprocess.check_output(command, text=True)
    report = json.loads(data)
    assert report["review_required"] and report["without_notice_files"] == 1
    entries = {component["name"]: component for component in report["components"]}
    digest = hashlib.sha256(b"fixture").hexdigest()
    assert entries["example"]["files"] == {"terms.txt": digest}
    assert entries["example.org/dep"]["files"] == {"LICENSE-MIT": digest}
    assert entries["example.org/dep"]["version"] is None
    assert entries["example.org/demo"]["files"] == {}
    (dep / "LICENSE-MIT").write_text("changed")
    assert subprocess.check_output(command, text=True) != data
print("Offline notice declarations, replacements, redaction, missing files and digest changes passed")
