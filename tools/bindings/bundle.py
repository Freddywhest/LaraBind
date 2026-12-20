"""Create the runtime index for an assembled LaraBind build directory."""

import hashlib


def file_digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write_index(root, providers, canonical, *, extra=()):
    required = ["manifest.json", "php/Bindings.php", "php/BindingCodec.php"]
    files = {name: file_digest(root / name) for name in [*required, *providers.values(), *extra]}
    index = {"schema": 1, "abi": "1.2", "files": files, "providers": providers}
    (root / "bundle.json").write_bytes(canonical(index))
