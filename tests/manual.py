"""Check local documentation references and execute the parallel map example."""
from pathlib import Path
import json
import os
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
examples = ROOT / "examples/native"
for page in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md"), *ROOT.glob("tests/**/README.md")]:
    for link in re.findall(r"\]\(([^)]+)\)", page.read_text()):
        if ":" not in link and not (page.parent / link.split("#")[0]).exists():
            raise ValueError(f"{page}: {link}")
for config in examples.glob("*.json"):
    json.loads(config.read_text())

rust = (examples / "parallel.rs").read_text()
with tempfile.TemporaryDirectory() as tmp:
    crate = Path(tmp)
    (crate / "src").mkdir()
    adapter = json.dumps(str(ROOT / "adapters/rust"))
    (crate / "Cargo.toml").write_text(
        '[package]\nname="manual"\nversion="0.1.0"\nedition="2024"\n[dependencies]\n'
        f'larabind-rust-adapter={{path={adapter}}}\n')
    generated = subprocess.check_output(
        ["python3", ROOT / "tools/bindings/larabind.py", "generate",
         ROOT / "tests/bindings/fixture/project.json", "--output", crate / "generated"], text=True)
    (crate / "src/lib.rs").write_text("#![allow(dead_code)]\n" + (examples / "billing.rs").read_text())
    (crate / "billing.php").write_text((examples / "billing.php").read_text())
    subprocess.run(["php", "-l", crate / "billing.php"], check=True)
    (crate / "shipping.go").write_text((examples / "shipping.go").read_text())
    subprocess.run(["go", "test", "shipping.go"], cwd=crate, check=True)
    (crate / "src/main.rs").write_text(rust + '''
fn main() {
    assert_eq!(chunk_lengths(vec!["é".into(), "abc".into()]).unwrap(), [2, 3]);
}
''')
    subprocess.run(["cargo", "run", "--quiet", "--offline"], cwd=crate, check=True,
                   env=os.environ | {"LARABIND_RUST_IMPORTS": str(Path(generated.strip()) / "rust/imports.rs")})
print("Manual links, JSON and Rust parallel example passed")
