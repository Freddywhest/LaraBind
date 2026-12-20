"""Maintain trusted native workspace members described by setup.json."""

from contextlib import contextmanager
import json
import os
import re
from pathlib import Path
import tempfile
import tomllib

from build import ROOT, activate, output_lock, prepare, run
from setup import GO_MODULE, GO_VERSION, RUST_PACKAGE, RUST_VERSION, verify_modes


@contextmanager
def restore_on_failure(paths):
    snapshots = {}
    for path in paths:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"expected a regular metadata file: {path.name}")
        snapshots[path] = (path.read_bytes(), path.stat().st_mode) if path.exists() else None
    try:
        yield
    except BaseException:
        for path, snapshot in snapshots.items():
            if snapshot is None:
                path.unlink(missing_ok=True)
            elif path.is_symlink() or not path.exists() or path.read_bytes() != snapshot[0]:
                with tempfile.TemporaryDirectory(dir=path.parent) as directory:
                    restored = Path(directory) / path.name
                    restored.write_bytes(snapshot[0])
                    restored.chmod(snapshot[1])
                    restored.replace(path)
        raise


def cargo_root(manifest):
    if manifest.name != "Cargo.toml" or "package" not in tomllib.loads(manifest.read_text()):
        raise ValueError("select a Cargo package manifest, not a virtual workspace")
    cargo = os.getenv("CARGO", "cargo")
    path = Path(run([cargo, "locate-project", "--workspace", "--message-format", "plain",
                     "--manifest-path", manifest], cwd=manifest.parent).strip())
    if not manifest.is_relative_to(path.parent):
        raise ValueError("expected a Cargo member inside its workspace")
    return path


def go_workspace(root):
    go = os.getenv("GO", "go")
    active = run([go, "env", "GOWORK"], cwd=root, env={"GOTOOLCHAIN": "local"}).strip()
    if active in ("", "off"):
        return None
    work = Path(active)
    if work.is_symlink() or not root.is_relative_to(work.parent):
        raise ValueError("expected an enclosing Go workspace")
    data = json.loads(run([go, "work", "edit", "-json"], cwd=root, env={"GOTOOLCHAIN": "local"}))
    if not any((work.parent / item["DiskPath"]).resolve() == root for item in data.get("Use") or []):
        raise ValueError("selected module is absent from go.work")
    if any(item["Old"]["Path"] in {GO_MODULE, "larabind.local/go-adapter"} for item in data.get("Replace") or []):
        raise ValueError("workspace replacement of a managed dependency is forbidden")
    return work


def lock_inventory(args):
    result = {}
    if args.rust_manifest:
        workspace = cargo_root(args.rust_manifest)
        lock = tomllib.loads(workspace.with_name("Cargo.lock").read_text())
        result["cargo"] = [{"name": pkg["name"], "version": pkg["version"],
                            "checksum": pkg.get("checksum"), "dependencies": pkg.get("dependencies", [])}
                           for pkg in lock["package"]]
    if args.go_module:
        go_workspace(args.go_module)
        go = os.getenv("GO", "go")
        graph = run([go, "list", "-mod=readonly", "-deps", "-f",
                     "{{if .Module}}{{.Module.Path}} {{.Module.Version}}{{end}}", "./..."],
                    cwd=args.go_module, env={"GOTOOLCHAIN": "local"})
        result["go"] = sorted(set(line.strip() for line in graph.splitlines() if line.strip()))
    return result


def rust_project(manifest, mode, action):
    cargo = os.getenv("CARGO", "cargo")
    root = manifest.parent
    data = tomllib.loads(manifest.read_text())
    cargo_root(manifest)
    deps = data.get("dependencies", {})
    if "larabind-rust-adapter" not in deps:
        run([cargo, "add", "--path", ROOT / "adapters/rust"], cwd=root)
    if mode == "official":
        dep = deps.get(RUST_PACKAGE)
        version = dep.get("version") if isinstance(dep, dict) else dep
        if dep is not None and version != f"={RUST_VERSION}" and action != "update":
            raise ValueError("conflicting Laravel Rust pin, review before explicit update")
        if dep is None or version != f"={RUST_VERSION}":
            if isinstance(dep, dict) and set(dep) - {"version", "features", "default-features"}:
                raise ValueError("custom Laravel Rust dependency requires manual review")
            command = [cargo, "add", f"{RUST_PACKAGE}@={RUST_VERSION}"]
            if dep is None or isinstance(dep, dict) and not dep.get("default-features", True):
                command.append("--no-default-features")
            run(command, cwd=root)
    version = run([os.getenv("RUSTC", "rustc"), "-vV"], cwd=root)
    target = next(line[6:] for line in version.splitlines() if line.startswith("host: "))
    run([cargo, "metadata", "--format-version=1", "--filter-platform", target], cwd=root)


def go_project(root, mode, action):
    go = os.getenv("GO", "go")

    def execute(*args):
        return run([go, *args], cwd=root, env={"GOWORK": "off", "GOTOOLCHAIN": "local"})

    go_workspace(root)
    data = json.loads(execute("mod", "edit", "-json"))
    replacements = {r["Old"]["Path"] for r in data.get("Replace") or []}
    adapter = "larabind.local/go-adapter"
    if adapter not in replacements:
        execute("mod", "edit", f"-replace={adapter}={ROOT / 'adapters/go'}")
    if mode == "official":
        if GO_MODULE in replacements:
            raise ValueError("official Go mode forbids Laravel replacement")
        pins = {r["Path"]: r["Version"] for r in data.get("Require") or []}
        if pins.get(GO_MODULE, GO_VERSION) != GO_VERSION and action != "update":
            raise ValueError("conflicting Laravel Go pin, review before explicit update")
        execute("mod", "edit", f"-require={GO_MODULE}@{GO_VERSION}")
    execute("mod", "tidy")
    # Generated providers import the adapter only during a build.
    execute("mod", "edit", f"-require={adapter}@v0.0.0")
    if mode == "official":
        execute("mod", "edit", f"-require={GO_MODULE}@{GO_VERSION}")
        execute("mod", "download", GO_MODULE)
    execute("mod", "verify")


def edit_direct(args, request):
    """Change one direct requirement without running tidy on unrelated imports."""
    language, name, version = request.language, request.package, request.version
    adding = request.command == "add"
    if language not in args.modes:
        raise ValueError("selected language is disabled")
    if name in {"larabind-rust-adapter", "larabind-attributes", "larabind.local/go-adapter",
                RUST_PACKAGE, GO_MODULE}:
        raise ValueError("managed dependencies require setup or repair")
    if adding and not re.fullmatch(r"v?\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?", version):
        raise ValueError("select an exact registry version")
    if language == "rust":
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", name) or (adding and version.startswith("v")):
            raise ValueError("expected a Cargo crate name and a version such as 1.0.0")
        manifest = args.rust_manifest
        project = tomllib.loads(manifest.read_text())
        cargo_root(manifest)
        deps = project.get("dependencies", {})
        if adding == (name in deps):
            raise ValueError("crate already declared" if adding else "crate is not a direct dependency")
        if not adding and isinstance(deps[name], dict) and deps[name].get("package") in {
                "larabind-rust-adapter", "larabind-attributes", RUST_PACKAGE}:
            raise ValueError("managed dependencies require setup or repair")
        cargo = os.getenv("CARGO", "cargo")
        run([cargo, "add", f"{name}@={version}"] if adding else [cargo, "remove", name], cwd=manifest.parent)
        run([cargo, "metadata", "--format-version=1"], cwd=manifest.parent)
        return

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._~-]*(?:/[A-Za-z0-9_~][A-Za-z0-9._~-]*)+", name):
        raise ValueError("expected a Go module path")
    if adding and not version.startswith("v"):
        raise ValueError("Go versions require the v prefix")
    root = args.go_module
    go = os.getenv("GO", "go")
    go_workspace(root)

    def execute(*cmd):
        return run([go, *cmd], cwd=root, env={"GOWORK": "off", "GOTOOLCHAIN": "local"})

    data = json.loads(execute("mod", "edit", "-json"))
    if name == data["Module"]["Path"] or any(item["Old"]["Path"] == name for item in data.get("Replace") or []):
        raise ValueError("cannot edit the application or a replaced module")
    deps = {item["Path"]: item for item in data.get("Require") or []}
    if adding == (name in deps) or (name in deps and deps[name].get("Indirect")):
        raise ValueError("module already declared" if adding else "module is not a direct dependency")
    execute("mod", "edit", f"-require={name}@{version}" if adding else f"-droprequire={name}")
    if adding:
        execute("mod", "download", name)
        selected = json.loads(execute("list", "-mod=readonly", "-m", "-json", name))
        if selected.get("Version") != version or selected.get("Replace"):
            raise ValueError("requested Go version is not the selected version")
    execute("mod", "verify")


def maintain(action, args, discover, tags, canonical, request=None):
    if action == "doctor":
        result = verify_modes(args, discover(args.project))
        if getattr(request, "dependencies", False):
            result["dependencies"] = lock_inventory(args)
        return json.dumps(result, sort_keys=True)
    files = []
    if args.rust_manifest:
        workspace = cargo_root(args.rust_manifest)
        files.extend([args.rust_manifest, workspace.with_name("Cargo.lock")])
        if workspace != args.rust_manifest:
            files.append(workspace)
    if args.go_module:
        files.extend([args.go_module / "go.mod", args.go_module / "go.sum"])
        work = go_workspace(args.go_module)
        if work:
            files.extend([work, work.with_name("go.work.sum")])
    if set(args.modes) != {name for name, path in (
            ("rust", args.rust_manifest), ("go", args.go_module)) if path}:
        raise ValueError("mode and native project paths must match")
    with output_lock(args.output), restore_on_failure(files):
        if action in ("add", "remove"):
            edit_direct(args, request)
        else:
            if args.rust_manifest:
                rust_project(args.rust_manifest, args.modes["rust"], action)
            if args.go_module:
                go_project(args.go_module, args.modes["go"], action)
        discovery = discover(args.project)
        bundle = prepare(discovery, args, tags, canonical)
        activate(bundle, discovery["manifest"]["sha256"], canonical)
        return bundle
