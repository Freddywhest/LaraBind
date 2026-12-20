"""Stage one pre-signed application profile into a private Composer distribution."""
import argparse
import json
from pathlib import Path
import shutil
import tarfile
import tempfile


def stage(settings, output):
    data = json.loads(settings.read_text())
    base = settings.parent
    if "php_bootstrap" in data:
        raise ValueError("Use explicit installation for application-specific PHP bootstrap paths")
    sdk = base / data["sdk"]
    with tarfile.open(sdk, "r:gz") as archive:
        meta = json.load(archive.extractfile("larabind/sdk.json"))
    target = "-".join([meta["os"], meta["machine"], meta["php_version"], "zts" if meta["zts"] else "nts"])
    if not target.replace("-", "").replace(".", "").replace("_", "").isalnum():
        raise ValueError("Invalid SDK target")
    bundle = base / data["bundle"]
    build = json.loads((bundle / "build.json").read_bytes())
    if build["platform"] != meta["os"] or build["machine"] != meta["machine"] or build["profile"] != "release":
        raise ValueError("Mismatched release target")
    modes = build["setup"]
    if not modes or not modes.keys() <= {"rust", "go"} or any(v["mode"] not in {"plain", "official"} for v in modes.values()):
        raise ValueError("Invalid release modes")
    profile = "-".join(modes.get(lang, {}).get("mode", "off") for lang in ("rust", "go"))
    dest = output / target / profile
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise ValueError("Profile already exists")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp) / "profile"
        folder.mkdir()
        for key, name in (("sdk", "sdk.tar.gz"), ("sdk_signature", "sdk.sig"),
                          ("bundle_signature", "bundle.sig"), ("public_key", "release.pub")):
            shutil.copyfile(base / data[key], folder / name)
            data[key] = name
        # Only ship indexed release files, excluding sources and build intermediates.
        index = json.loads((bundle / "bundle.json").read_bytes())
        for name in ["bundle.json", *index["files"]]:
            if not name or Path(name).is_absolute() or ".." in Path(name).parts or str(Path(name)) != name:
                raise ValueError("Invalid release member")
            member = bundle / name
            if member.resolve() != bundle.resolve() / name:
                raise ValueError("Invalid release link")
            path = folder / "app" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(member, path)
        data.update(bundle="app", destination=".larabind")
        (folder / "release.json").write_text(json.dumps(data, indent=2) + "\n")
        folder.rename(dest)
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("settings", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(stage(args.settings, args.output))
