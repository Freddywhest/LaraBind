"""Query OSV for public registry dependencies from the repository lock files."""
import json
from pathlib import Path
import tomllib
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def dependencies():
    for name in ("Cargo.lock", "tools/bindings/rust/Cargo.lock", "tests/feasibility/laravel/rust/Cargo.lock",
                 "tests/laravel/orm/rust/Cargo.lock"):
        for entry in tomllib.loads((ROOT / name).read_text())["package"]:
            if entry.get("source") == "registry+https://github.com/rust-lang/crates.io-index":
                yield ("crates.io", entry["name"], entry["version"])
    for name in ("tests/feasibility/laravel/go/go.sum", "tests/laravel/orm/go/go.sum"):
        for line in (ROOT / name).read_text().splitlines():
            module, version, _ = line.split()
            if not version.endswith("/go.mod"):
                yield ("Go", module, version.removeprefix("v"))


def audit(packages):
    queries = [{"package": {"ecosystem": ecosystem, "name": name}, "version": version}
               for ecosystem, name, version in packages]
    request = Request("https://api.osv.dev/v1/querybatch", data=json.dumps({"queries": queries}).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=30) as response:
        results = json.load(response)["results"]
    for package, result in zip(packages, results, strict=True):
        for finding in result.get("vulns", []):
            yield (*package, finding["id"])


if __name__ == "__main__":
    packages = sorted(set(dependencies()))
    findings = []
    for start in range(0, len(packages), 100):
        findings.extend(audit(packages[start:start+100]))
    print(f"Reviewed {len(packages)} public package versions, {len(findings)} advisory matches")
    for entry in findings:
        print(*entry)
    raise SystemExit(bool(findings))
