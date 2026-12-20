"""Load noninteractive setup settings and check explicitly selected providers."""

from argparse import Namespace
import json
import os
from pathlib import Path
import tomllib

from build import run

PATH_SETTINGS = {
    "project", "output", "rust_manifest", "go_module", "php_bootstrap",
    "extension", "ffi_library", "ffi_header",
}
RUST_PACKAGE = "laravel-rust"
RUST_VERSION = "0.3.0"
RUST_SOURCE = "registry+https://github.com/rust-lang/crates.io-index"
RUST_SUM = "59366132999ea50a4e84ddffdce03be71a457b3da391df31f26067eb5ad11c90"
GO_MODULE = "go.laravel.com"
GO_VERSION = "v0.3.0"
GO_SUM = "h1:sO8bmR9qStu9X/FzBOOqWXScab2PGRmmbRG6gxO7xeU="
GO_MANIFEST_SUM = "h1:PQAHNs39pSga2RCkQ/PS/6VRZZao52Ahgo089Vv6UeE="


def load(path):
    path = path.resolve(strict=True)
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("setup settings must be a JSON object")
    unknown = data.keys() - PATH_SETTINGS - {"modes", "release", "watch", "worker", "worker_budget", "worker_count"}
    if unknown:
        raise ValueError(f"unknown setup settings: {', '.join(sorted(unknown))}")
    paths = {}
    for key in PATH_SETTINGS:
        value = data.get(key)
        if value is not None and (not isinstance(value, str) or not value):
            raise ValueError(f"setup {key} must be a nonempty path")
        paths[key] = (path.parent / value).resolve() if value is not None else None
    if paths["project"] is None or paths["output"] is None:
        raise ValueError("setup requires project and output paths")
    if not isinstance(data.get("release", False), bool):
        raise ValueError("setup release must be a boolean")
    modes = data.get("modes")
    if not isinstance(modes, dict) or modes.keys() - {"rust", "go"} or any(
        value not in ("plain", "official") for value in modes.values()
    ):
        raise ValueError("setup modes must select plain or official for each native language")
    for key in ("watch", "worker"):
        values = data.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
            raise ValueError(f"setup {key} must be an array of nonempty strings")
    limits = {}
    if "worker_budget" in data:
        budget = data["worker_budget"]
        languages = [role for role in ("rust", "go") if role in modes]
        n = len(languages)
        if not n or type(budget) is not int or not n <= budget <= 32 * n:
            raise ValueError("worker_budget requires 1 to 32 workers per enabled provider")
        share, extra = divmod(budget, n)
        limits = {role: share + int(i < extra) for i, role in enumerate(languages)}
    count = data.get("worker_count", 1)
    if type(count) is not int or not 1 <= count <= 32:
        raise ValueError("worker_count must be an integer from 1 to 32")
    args = Namespace(**paths, worker_limits=limits, worker_count=count,
                     release=data.get("release", False), modes=modes)
    return args, data.get("watch", []), data.get("worker", [])


def check_rust(path):
    cargo = os.environ.get("CARGO", "cargo")
    compiler = run([os.environ.get("RUSTC", "rustc"), "-vV"], cwd=path.parent)
    target = next(line.removeprefix("host: ") for line in compiler.splitlines() if line.startswith("host: "))
    result = json.loads(run([cargo, "metadata", "--locked", "--format-version=1", "--manifest-path", path,
                             "--filter-platform", target], cwd=path.parent))
    app = next((item for item in result["packages"] if Path(item["manifest_path"]).resolve() == path), None)
    if app is None:
        raise ValueError("official Rust mode requires an application Cargo package")
    node = next(item for item in result["resolve"]["nodes"] if item["id"] == app["id"])
    declared = [item for item in app["dependencies"] if item["name"] == RUST_PACKAGE and item["kind"] is None]
    resolved = {item["pkg"] for item in node["deps"] if any(kind["kind"] is None for kind in item["dep_kinds"])}
    pin = next((item for item in result["packages"] if item["id"] in resolved and item["name"] == RUST_PACKAGE
                and item["version"] == RUST_VERSION and item["source"] == RUST_SOURCE
                and item["license"] == "MIT"), None)
    lock = tomllib.loads((Path(result["workspace_root"]) / "Cargo.lock").read_text())
    locked = any(item.get("name") == RUST_PACKAGE and item.get("version") == RUST_VERSION
                 and item.get("source") == RUST_SOURCE and item.get("checksum") == RUST_SUM
                 for item in lock["package"])
    if len(declared) != 1 or declared[0]["req"] != f"={RUST_VERSION}" or pin is None or not locked:
        raise ValueError(f"official Rust mode requires direct, locked crates.io {RUST_PACKAGE} ={RUST_VERSION} (MIT)")
    features = next(item["features"] for item in result["resolve"]["nodes"] if item["id"] == pin["id"])
    return {"package": RUST_PACKAGE, "version": RUST_VERSION, "license": "MIT", "features": sorted(features),
            "checksum": RUST_SUM}


def check_go(path):
    go = os.environ.get("GO", "go")
    env = {"GOTOOLCHAIN": "local"}
    result = json.loads(run([go, "list", "-m", "-e", "-mod=readonly", "-json", GO_MODULE], cwd=path, env=env))
    sums = set((path / "go.sum").read_text().splitlines())
    if (result.get("Path") != GO_MODULE or result.get("Version") != GO_VERSION or result.get("Indirect") or result.get("Replace")
            or f"{GO_MODULE} {GO_VERSION} {GO_SUM}" not in sums
            or f"{GO_MODULE} {GO_VERSION}/go.mod {GO_MANIFEST_SUM}" not in sums):
        raise ValueError(f"official Go mode requires direct, locked {GO_MODULE} {GO_VERSION} (MIT)")
    return {"package": GO_MODULE, "version": GO_VERSION, "license": "MIT", "checksum": GO_SUM,
            "manifest_checksum": GO_MANIFEST_SUM}


def verify_modes(args, discovery):
    providers = {entry["language"] for entry in discovery["manifest"]["exports"]} - {"php"}
    if args.modes.keys() != providers:
        raise ValueError("setup modes must match the discovered native provider languages")
    selected = {}
    for role, mode in sorted(args.modes.items()):
        selected[role] = {"mode": mode}
        if mode == "official":
            selected[role].update(check_rust(args.rust_manifest) if role == "rust" else check_go(args.go_module))
    return selected
