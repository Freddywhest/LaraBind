"""A selected application member shares root locks with unrelated siblings."""
import json
from pathlib import Path
import sys
import tempfile
import subprocess

from generation import ROOT, TARGET, TOOL
sys.path.insert(0, str(TOOL.parent))
from wizard import scaffold

TARGET.mkdir(exist_ok=True, parents=True)
with tempfile.TemporaryDirectory(dir=TARGET) as tmp:
    root = Path(tmp)
    scaffold(root, dict(modes={"rust": "plain", "go": "plain"}, project="project.json", output="build",
                        extension=str(ROOT / "target/interop/larabind.so")))
    cargo = root / "rust/Cargo.toml"
    cargo.write_text(cargo.read_text().replace("[workspace]\n", ""))
    (root / "rust/Cargo.lock").unlink()
    workspace = root / "Cargo.toml"
    workspace.write_text('[workspace]\nmembers = ["rust","support"]\nresolver="3"\n')
    (root / "support/src").mkdir(parents=True)
    other = root / "support/Cargo.toml"
    other.write_text('[package]\nname="sibling"\nversion="0.1.0"\nedition="2024"\n')
    (root / "support/src/lib.rs").write_text("pub fn sibling() {}")
    (root / "peer").mkdir()
    peer = root / "peer/go.mod"
    peer.write_text("module example.local/peer\n\ngo 1.27\n")
    work = root / "go.work"
    work.write_text('go 1.27\nuse (\n ./go\n ./peer\n)\n')
    protected = {path: path.read_bytes() for path in (workspace, other, peer, work)}

    def run(action, *args, success=True):
        output = subprocess.run([sys.executable, TOOL, action, root / "setup.json", *args],
                                capture_output=True, text=True, timeout=180)
        assert (output.returncode == 0) == success, output.stdout + output.stderr
        return output.stdout if success else output.stderr

    run("install", "--yes")
    inventory = json.loads(run("doctor", "--dependencies"))["dependencies"]
    assert any(pkg["name"] == "sibling" for pkg in inventory["cargo"])
    assert "larabind.local/application" in inventory["go"], inventory
    assert all(p.read_bytes() == initial for p, initial in protected.items())
    tracked = [cargo, root / "Cargo.lock", root / "go/go.mod", root / "build/current.json"]
    snapshot = {p: p.read_bytes() for p in tracked}
    source = root / "rust/lib.rs"
    source.write_text(source.read_text() + "\nfn broken() { missing_call(); }\n")
    error = run("add", "--language", "rust", "--package", "itoa", "--version", "1.0.19", "--yes", success=False)
    assert "missing_call" in error, error
    assert all(p.read_bytes() == initial for p, initial in snapshot.items())
    work.write_text(work.read_text() + "replace go.laravel.com => ./peer\n")
    assert "replacement" in run("repair", "--yes", success=False)
    assert all(p.read_bytes() == initial for p, initial in snapshot.items())
    print("Member selection, dependency inventory, shared lock rollback and managed replacement checks passed")
