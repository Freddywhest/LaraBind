"""Compile application providers using their project package managers."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import tempfile

from bundle import file_digest, write_index
from generate import publish
from services import service_files

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def run(args, *, cwd=None, env=None):
    result = subprocess.run(args, cwd=cwd, env=os.environ | (env or {}), check=False,
                            capture_output=True, text=True, timeout=600)
    if result.returncode:
        diagnostics = []
        if "--message-format=json" in args:
            for line in result.stdout.splitlines():
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rendered = message.get("message", {}).get("rendered")
                if rendered:
                    diagnostics.append(rendered.rstrip())
        detail = "\n".join([*diagnostics, result.stderr.strip()]).strip() or result.stdout.strip()
        raise ValueError(f"{Path(args[0]).name} failed: {detail}")
    return result.stdout


def build_rust(path, generated, target, suffix, release):
    cargo = os.environ.get("CARGO", "cargo")
    command = [cargo, "build", "--locked", "--lib", "--message-format=json", "--manifest-path", path]
    if release:
        command.append("--release")
    result = run(command, cwd=path.parent, env={
        "CARGO_TARGET_DIR": str(target),
        "POLYBIND_RUST_EXPORTS": str(generated / "rust/exports.rs"),
        "POLYBIND_RUST_IMPORTS": str(generated / "rust/imports.rs"),
        "LARABIND_RUST_EXPORTS": str(generated / "rust/exports.rs"),
        "LARABIND_RUST_IMPORTS": str(generated / "rust/imports.rs"),
    })
    artifacts = []
    for line in result.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (item.get("reason") == "compiler-artifact"
                and Path(item.get("manifest_path", "")).resolve() == path
                and "cdylib" in item.get("target", {}).get("crate_types", [])):
            artifacts.extend(Path(filename) for filename in item["filenames"] if filename.endswith(suffix))
    if len(artifacts) != 1:
        raise ValueError("the Rust manifest must build one cdylib with the generated export include")
    return artifacts[0]


def build_go(module, generated, target, release):
    go = os.environ.get("GO", "go")
    flags = shlex.join(["-I" + str(ROOT / include) for include in ("include", "adapters/go")])
    # Use the application's own module and dependency graph. The temporary
    # package makes local replacements and internal package rules unchanged.
    with tempfile.TemporaryDirectory(prefix="larabind_generated_", dir=module) as folder:
        package = Path(folder)
        shutil.copytree(generated / "go", package, dirs_exist_ok=True)
        command = [go, "build", "-mod=readonly", "-buildmode=c-shared", "-o", target]
        if release:
            command.append("-ldflags=-s -w")
        command.append(f"./{package.name}")
        run(command, cwd=module, env={
            "GOTOOLCHAIN": "local", "CGO_ENABLED": "1",
            "CGO_CFLAGS": (os.environ.get("CGO_CFLAGS", "") + " " + flags).strip(),
        })


def verify_bundle(path, args, expected):
    php = os.environ.get("PHP", "php")
    command = [php]
    extension = args.extension.resolve(strict=True) if args.extension else None
    if extension is not None:
        command += ["-d", f"extension={extension}"]
    command += [HERE / "verify.php", path, expected]
    command.append(str(args.php_bootstrap.resolve(strict=True)) if args.php_bootstrap else "")
    if extension is None:
        command += [args.ffi_library.resolve(strict=True), args.ffi_header.resolve(strict=True)]
    if not run(command).endswith("\nLaraBind bundle verified\n"):
        raise ValueError("PHP exited without completing bundle verification")


@contextmanager
def output_lock(destination):
    if platform.system() not in ("Darwin", "Linux"):
        raise ValueError("automatic native builds currently target Darwin and Linux")
    import fcntl

    destination.mkdir(parents=True, exist_ok=True)
    with (destination / ".larabind.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("another LaraBind build or watcher owns this output") from error
        yield


def activate(published, manifest, canonical):
    with tempfile.TemporaryDirectory(prefix=".activate-", dir=published.parent) as stage:
        pointer = Path(stage) / "current.json"
        pointer.write_bytes(canonical({
            "build": published.name, "bundle_sha256": published.name, "manifest": manifest,
        }))
        pointer.replace(published.parent / "current.json")


def prepare(discovery, args, tags, canonical):
    destination = args.output.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    roles = {item["language"] for item in discovery["manifest"]["exports"]}
    if not roles:
        raise ValueError("no supported exports to build")
    if "php" in roles and args.php_bootstrap is None:
        raise ValueError("a PHP bootstrap is required to verify declared PHP exports")
    if ("rust" in roles) != (args.rust_manifest is not None) or ("go" in roles) != (args.go_module is not None):
        raise ValueError("specify --rust-manifest and --go-module for exactly the native provider languages in use")
    setup_modes = None
    if hasattr(args, "modes"):
        from setup import verify_modes
        setup_modes = verify_modes(args, discovery)
    system = platform.system()
    suffix = ".dylib" if system == "Darwin" else ".so"
    with tempfile.TemporaryDirectory(prefix=".build-", dir=destination) as folder:
        stage = Path(folder)
        limits = getattr(args, "worker_limits", {})
        generated = publish(discovery, stage / "source", tags, canonical, limits)
        bundle = stage / "bundle"
        shutil.copytree(generated, bundle)
        (bundle / "native").mkdir()
        providers = {}
        toolchains = {}
        if "rust" in roles:
            manifest = args.rust_manifest.resolve(strict=True)
            native = build_rust(manifest, generated, stage / "rust-target", suffix, args.release)
            providers["rust"] = f"native/rust{suffix}"
            shutil.copyfile(native, bundle / providers["rust"])
            toolchains["cargo"] = run([os.environ.get("CARGO", "cargo"), "--version"]).strip()
        if "go" in roles:
            module = args.go_module.resolve(strict=True)
            if not (module / "go.mod").is_file():
                raise ValueError("--go-module must point to a Go module root")
            native = stage / f"go{suffix}"
            build_go(module, generated, native, args.release)
            providers["go"] = f"native/go{suffix}"
            shutil.copyfile(native, bundle / providers["go"])
            toolchains["go"] = run([os.environ.get("GO", "go"), "version"]).strip()
        (bundle / "build.json").write_bytes(canonical({
            "source_generation": generated.name,
            "platform": system, "machine": platform.machine(),
            "profile": "release" if args.release else "debug",
            "toolchains": toolchains,
            **({"worker_limits": limits} if limits else {}),
            **({"setup": setup_modes} if setup_modes is not None else {}),
        }))
        extra = ["build.json"]
        for path in sorted(bundle.glob("php/*/Objects/*.php")):
            run([os.environ.get("PHP", "php"), "-l", path])
            extra.append(path.relative_to(bundle).as_posix())
        if "streams" in discovery:
            extra.append("php/Streams.php")
        for name, source in service_files(discovery["manifest"], discovery.get("source_locations")):
            path = bundle / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
            run([os.environ.get("PHP", "php"), "-l", path])
            extra.append(name)
        write_index(bundle, providers, canonical, extra=extra)
        digest = file_digest(bundle / "bundle.json")
        published = destination / digest
        try:
            bundle.rename(published)
        except OSError:
            if not published.is_dir():
                raise
        # Validate the final location and the same index a later host can pin.
        # A failed verification never changes the active pointer.
        verify_bundle(published, args, digest)
        return published


def build(discovery, args, tags, canonical):
    with output_lock(args.output.resolve()):
        published = prepare(discovery, args, tags, canonical)
        activate(published, discovery["manifest"]["sha256"], canonical)
    return published
