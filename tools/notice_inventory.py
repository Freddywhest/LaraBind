"""Collect local evidence for a human dependency notice review. Never publishes files."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import subprocess


def run(*args, cwd):
    return subprocess.check_output(args, cwd=cwd, text=True, env=os.environ | {
        "CARGO_NET_OFFLINE": "true", "GOPROXY": "off", "GOWORK": "off", "GOTOOLCHAIN": "local",
    })


def evidence(folder, explicit=None):
    folder = Path(folder).resolve(strict=True)
    files = [p for p in folder.iterdir() if p.name.upper().startswith(
        ("LICENSE", "LICENCE", "COPYING", "NOTICE", "COPYRIGHT", "PATENTS", "UNLICENSE"))]
    if explicit:
        files.append(folder / explicit)
    result = {}
    for path in files:
        if not path.is_file() or not path.resolve().is_relative_to(folder):
            continue
        data = path.read_bytes()
        if data.strip():
            result[str(path.resolve().relative_to(folder))] = hashlib.sha256(data).hexdigest()
    return result


def cargo(directory):
    target = next(line.split()[1] for line in run("rustc", "-vV", cwd=directory).splitlines()
                  if line.startswith("host:"))
    graph = json.loads(run(os.getenv("CARGO", "cargo"), "metadata", "--format-version=1",
                           "--locked", "--offline", "--filter-platform", target, cwd=directory))
    for package in graph["packages"]:
        yield dict(ecosystem="cargo", name=package["name"], version=package["version"],
                   origin="local" if not package["source"] else package["source"].partition("+")[0],
                   declaration=package["license"],
                   files=evidence(Path(package["manifest_path"]).parent, package["license_file"]))


def modules(directory):
    # Collect the effective module, including local replacements. No source paths in the report.
    rows = run(os.getenv("GO", "go"), "list", "-deps", "-mod=readonly", "-json=Module", "./...", cwd=directory)
    decoder = json.JSONDecoder()
    seen = set()
    offset = 0
    while offset < len(rows):
        row, offset = decoder.raw_decode(rows, offset)
        while offset < len(rows) and rows[offset].isspace():
            offset += 1
        if not row.get("Module"):
            continue
        module = row["Module"].get("Replace", row["Module"])
        if module["Dir"] in seen:
            continue
        seen.add(module["Dir"])
        folder = Path(module["Dir"])
        name = module["Path"]
        if not module.get("Version"):
            # A replacement path can be an absolute development directory.
            name = json.loads(run(os.getenv("GO", "go"), "mod", "edit", "-json", cwd=folder))["Module"]["Path"]
        yield dict(ecosystem="go", name=name, version=module.get("Version"),
                   origin="module" if module.get("Version") else "local",
                   declaration=None, files=evidence(folder))


def report(rust, go):
    entries = sorted([*cargo(rust), *modules(go)], key=lambda item: (
        item["ecosystem"], item["name"], item["version"] or ""))
    if {item["ecosystem"] for item in entries} != {"cargo", "go"}:
        raise ValueError("Expected both Rust and Go dependency inventories")
    return {"review_required": True, "components": entries,
            "without_notice_files": sum(not item["files"] for item in entries)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust", type=Path)
    parser.add_argument("go", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.rust, args.go), sort_keys=True, indent=2))
