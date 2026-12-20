import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from generation import ROOT, FIXTURE, TARGET, generate

with tempfile.TemporaryDirectory(dir=TARGET) as tmp:
    root = Path(tmp)
    project = root / "project"
    shutil.copytree(FIXTURE, project)
    declared = project / "project.objects.json"
    contracts = [
        dict(language=language, name="CounterObject", open=op, params=["i64"], release=op + 3,
             methods={"increment": dict(id=op+1, params=[], result="i64"),
                      "incrementThroughPeer": dict(id=peer, params=[], result="i64")})
        for language, op, peer in (("rust", 100, 117), ("go", 110, 107))]
    declared.write_text(json.dumps(contracts))
    output = generate(project / "project.json", root / "output")
    for flag in (f"extension={ROOT}/target/interop/larabind.so", "ffi.enable=1"):
        subprocess.run(["php", "-d", flag, Path(__file__).with_name("objects.php"), output], check=True)
    for patch in [{"open": 220}, {"release": 101}, {"name": "Bad()Object"}, {"params": ["handle"]},
                  {"methods": {"__clone": dict(id=55, params=[], result="i64")}}]:
        declared.write_text(json.dumps([contracts[0] | patch]))
        try:
            generate(project / "project.json", root / "output")
        except subprocess.CalledProcessError as error:
            assert "larabind:" in error.stderr, error.stderr
        else:
            raise AssertionError(patch)
