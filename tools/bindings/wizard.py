"""Create an application in a new directory and verify it before returning."""

import json
import os
from pathlib import Path
import sys
import tempfile

from build import ROOT, build, run
from setup import GO_MODULE, GO_VERSION, RUST_PACKAGE, RUST_VERSION, load


def scaffold(root, settings):
    sources = {}
    modes = settings["modes"]
    if "rust" in modes:
        official = modes["rust"] == "official"
        crate = root / "rust"
        crate.mkdir()
        sources["rust"] = [{"crate": "app", "path": "rust/lib.rs"}]
        settings["rust_manifest"] = "rust/Cargo.toml"
        dependencies = f'larabind-rust-adapter = {{ path = {json.dumps(str(ROOT / "adapters/rust"))} }}\n'
        if official:
            dependencies += f'{RUST_PACKAGE} = {{ version = "={RUST_VERSION}", default-features = false }}\n'
        (crate / "Cargo.toml").write_text(
            '[package]\nname = "larabind-app"\nversion = "0.1.0"\nedition = "2024"\npublish = false\n'
            '[workspace]\n[lib]\npath = "lib.rs"\ncrate-type = ["cdylib"]\n[dependencies]\n' + dependencies)
        example = ('use laravel::str::Str;\npub fn slug(input: String) -> String { input.slug() }'
                   if official else 'pub fn echo(input: String) -> String { input }')
        (crate / "lib.rs").write_text(example + '\nmod generated { include!(env!("LARABIND_RUST_EXPORTS")); }\n')
        run([os.environ.get("CARGO", "cargo"), "generate-lockfile"], cwd=crate)
    if "go" in modes:
        official = modes["go"] == "official"
        module = root / "go"
        (module / "app").mkdir(parents=True)
        sources["go"] = ["go/app"]
        settings["go_module"] = "go"
        manifest = ("module larabind.local/application\n\ngo 1.27\n"
                    f'replace larabind.local/go-adapter => {json.dumps(str(ROOT / "adapters/go"))}\n')
        if official:
            manifest += f"require {GO_MODULE} {GO_VERSION}\n"
        (module / "go.mod").write_text(manifest)
        example = ('import "go.laravel.com/str"\n\nfunc Slug(input string) string { return str.Slug(input) }'
                   if official else 'func Echo(input string) string { return input }')
        (module / "app/service.go").write_text('package app\n\n' + example + '\n')
        go = os.environ.get("GO", "go")
        run([go, "mod", "tidy"], cwd=module, env={"GOTOOLCHAIN": "local"})
        # The adapter is imported by the generated package during compilation.
        run([go, "mod", "edit", "-require=larabind.local/go-adapter@v0.0.0"], cwd=module)
    (root / "project.json").write_text(json.dumps(sources, indent=2) + "\n")
    (root / "setup.json").write_text(json.dumps(settings, indent=2) + "\n")


def initialize(args, discover, tags, canonical):
    destination = args.project.absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("init requires a new application directory")
    modes = {}
    for role in ("rust", "go"):
        mode = getattr(args, role)
        if mode is None and not args.yes:
            mode = input(f"{role} [plain/official/off]: ").strip()
        if mode in ("plain", "official"):
            modes[role] = mode
        elif mode not in (None, "off"):
            raise ValueError(f"invalid {role} mode")
    if not modes:
        raise ValueError("select at least one native language")
    settings = {"modes": modes, "project": "project.json", "output": "build"}
    for key in ("extension", "ffi_library", "ffi_header"):
        value = getattr(args, key)
        if value:
            settings[key] = str(value.resolve(strict=True))
    print(f"Create {destination} with Cargo.toml and/or go.mod for {modes}. "
          f"Official pins are {RUST_PACKAGE} ={RUST_VERSION} and {GO_MODULE} {GO_VERSION}.",
          file=sys.stderr)
    if not args.yes and input("Resolve dependencies and build? [y/N] ").strip().lower() != "y":
        raise ValueError("setup cancelled")
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".larabind-init-") as temp:
        root = Path(temp) / "application"
        root.mkdir()
        scaffold(root, settings)
        config, _, _ = load(root / "setup.json")
        bundle = build(discover(config.project), config, tags, canonical)
        if destination.exists():
            raise ValueError("application directory appeared during setup")
        root.rename(destination)
        return destination / bundle.relative_to(root)
