#!/usr/bin/env python3
"""Source-driven LaraBind schema and binding tool."""

import argparse
from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE_TAGS = {
    "unit": 0,
    "bool": 1,
    "i8": 2,
    "i16": 2,
    "i32": 2,
    "i64": 2,
    "u8": 2,
    "u16": 2,
    "u32": 2,
    "f32": 3,
    "f64": 3,
    "text": 4,
    "bytes": 5,
    "u64": 5,
    "instant": 5,
    "map_text": 5,
    "optional_text": 5,
    "optional_i64": 5,
    "list_i64": 5,
    "list_text": 5,
}
IDENT = r"[A-Za-z_][A-Za-z0-9_]*"


class TagRegistry:
    """Lookup ABI value tags for both flat primitives and recursive schema tags."""

    def __getitem__(self, tag):
        if tag in BASE_TAGS:
            return BASE_TAGS[tag]
        if tag.startswith(("optional<", "list<", "map<", "record:", "enum:")):
            return 5
        raise KeyError(tag)

    def __contains__(self, tag):
        try:
            self[tag]
            return True
        except KeyError:
            return False


TAGS = TagRegistry()


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def scanner(args, cwd=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"{args[0]} exited {result.returncode}")
    return json.loads(result.stdout)


def input_path(root, name):
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError(f"source is outside the configured project: {name}")
    return path


def normalize_container(kind, inner_a, inner_b=None):
    if kind == "optional":
        if inner_a == "i64":
            return "optional_i64"
        if inner_a == "text":
            return "optional_text"
        return f"optional<{inner_a}>"
    if kind == "list":
        if inner_a == "i64":
            return "list_i64"
        if inner_a == "text":
            return "list_text"
        return f"list<{inner_a}>"
    if kind == "map":
        if inner_a == "text" and inner_b == "text":
            return "map_text"
        return f"map<{inner_a},{inner_b}>"
    raise ValueError(f"unknown container {kind}")


def split_top_comma(expr):
    depth = 0
    for idx, ch in enumerate(expr):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif ch == "," and depth == 0:
            return expr[:idx], expr[idx + 1:]
    return None


def collect_referenced_types(tag, types_map, out):
    if tag.startswith("optional<") and tag.endswith(">"):
        collect_referenced_types(tag[9:-1], types_map, out)
    elif tag.startswith("list<") and tag.endswith(">"):
        collect_referenced_types(tag[5:-1], types_map, out)
    elif tag.startswith("map<") and tag.endswith(">"):
        pair = split_top_comma(tag[4:-1])
        if pair is not None:
            collect_referenced_types(pair[1], types_map, out)
    elif tag.startswith(("record:", "enum:")) and tag not in out:
        schema = types_map[tag]
        if schema["kind"] == "record":
            out[tag] = {"fields": schema["fields"], "kind": "record"}
            for field in schema["fields"]:
                collect_referenced_types(field["type"], types_map, out)
        else:
            out[tag] = {
                "backing": schema["backing"],
                "kind": "enum",
                "variants": schema["variants"],
            }


def has_direct_record_cycle(type_id, types_map, visiting):
    if type_id in visiting:
        return True
    schema = types_map.get(type_id)
    if not schema or schema["kind"] != "record":
        return False
    next_visiting = visiting | {type_id}
    for field in schema["fields"]:
        ft = field["type"]
        if ft.startswith("record:") and has_direct_record_cycle(ft, types_map, next_visiting):
            return True
    return False


def scan_project(path):
    config = json.loads(path.read_text())
    unknown = config.keys() - {"php", "rust", "go", "exclude", "error_codes", "source_locations"}
    if unknown:
        raise ValueError(f"unknown project settings: {', '.join(sorted(unknown))}")
    root = path.resolve().parent
    php = os.environ.get("PHP", "php")
    go = os.environ.get("LARABIND_GO_SCANNER", HERE / "go/target/larabind-go-discover")
    rust = os.environ.get("LARABIND_RUST_SCANNER", HERE / "rust/target/debug/larabind-rust-discover")
    exclusions = config.get("exclude", [])

    raw_sources = []
    for source in config.get("php", []):
        location = input_path(root, source)
        data = scanner([php, HERE / "php.php", location])
        if isinstance(data, list):
            data = {"declarations": data, "types": [], "excluded_types": []}
        raw_sources.append(("php", "", data, location.relative_to(root).as_posix()))

    for item in config.get("rust", []):
        if not re.fullmatch(IDENT, item["crate"]):
            raise ValueError("Rust crate must be a binding-safe identifier")
        location = input_path(root, item["path"])
        data = scanner([rust, location])
        if isinstance(data, list):
            data = {"declarations": data, "types": [], "excluded_types": []}
        raw_sources.append(("rust", item["crate"], data, location.relative_to(root).as_posix()))

    for source in config.get("go", []):
        location = input_path(root, source)
        data = scanner([go, location], cwd=location)
        if not re.fullmatch(r"[A-Za-z0-9_./~+-]+", data["package"]):
            raise ValueError("Go module import path is unsupported")
        raw_sources.append(("go", data["package"], data, location.relative_to(root).as_posix()))

    # Step 1: Collect raw types and excluded types across all configured sources
    excluded_types = set()
    candidate_types = {}  # qname -> (language, package, raw_type, source)
    for language, package, data, source in raw_sources:
        for ex_name in data.get("excluded_types", []):
            qtype = f"{language}:{package + ':' if package else ''}{ex_name}"
            excluded_types.add(qtype)
        for tentry in data.get("types", []):
            tname = tentry["name"]
            qtype = f"{language}:{package + ':' if package else ''}{tname}"
            if any(fnmatchcase(qtype, glob) for glob in exclusions) or qtype in excluded_types:
                excluded_types.add(qtype)
                continue
            parts = re.split(r"\\|::", tname) if language == "php" else tname.split("::" if language == "rust" else ".")
            if not all(re.fullmatch(IDENT, part) for part in parts):
                continue
            identity = qtype.lower() if language == "php" else qtype
            if any((k.lower() if v[0] == "php" else k) == identity for k, v in candidate_types.items()):
                raise ValueError(f"duplicate type declaration: {qtype}")
            candidate_types[qtype] = (language, package, tentry, source)

    def lookup_qtype(ref_lang, current_lang, current_pkg, ref_name):
        if ref_lang == "php":
            target_q = f"php:{ref_name}"
            for qk in excluded_types:
                if qk.startswith("php:") and qk.lower() == target_q.lower():
                    return None, "excluded", qk
            for qk in candidate_types:
                if qk.startswith("php:") and qk.lower() == target_q.lower():
                    return qk, None, None
            return None, "unsupported", target_q
        pkg = current_pkg if ref_lang == current_lang else ""
        target_q = f"{ref_lang}:{pkg + ':' if pkg else ''}{ref_name}"
        if target_q in excluded_types or any(fnmatchcase(target_q, glob) for glob in exclusions):
            return None, "excluded", target_q
        if target_q in candidate_types:
            return target_q, None, None
        return None, "unsupported", target_q

    def resolve_tag(tag, language, package, allow_unit=False, depth=0):
        if depth > 16:
            return None, "unsupported", tag
        if tag == "unit":
            return ("unit", None, None) if allow_unit else (None, "unsupported", tag)
        if tag in BASE_TAGS:
            return tag, None, None
        if tag.startswith("ref:"):
            parts = tag.split(":", 2)
            if len(parts) != 3:
                return None, "unsupported", tag
            qk, err_kind, err_detail = lookup_qtype(parts[1], language, package, parts[2])
            if err_kind is not None:
                return None, err_kind, err_detail
            kind = candidate_types[qk][2]["kind"]
            return f"{kind}:{qk}", None, None
        if tag.startswith("optional<") and tag.endswith(">"):
            inner, err_kind, err_detail = resolve_tag(tag[9:-1], language, package, False, depth + 1)
            if err_kind is not None:
                return None, err_kind, err_detail
            return normalize_container("optional", inner), None, None
        if tag.startswith("list<") and tag.endswith(">"):
            inner, err_kind, err_detail = resolve_tag(tag[5:-1], language, package, False, depth + 1)
            if err_kind is not None:
                return None, err_kind, err_detail
            return normalize_container("list", inner), None, None
        if tag.startswith("map<") and tag.endswith(">"):
            pair = split_top_comma(tag[4:-1])
            if pair is None:
                return None, "unsupported", tag
            k_res, k_err, k_det = resolve_tag(pair[0], language, package, False, depth + 1)
            if k_err is not None:
                return None, k_err, k_det
            if k_res not in ("text", "i64"):
                return None, "unsupported", tag
            v_res, v_err, v_det = resolve_tag(pair[1], language, package, False, depth + 1)
            if v_err is not None:
                return None, v_err, v_det
            return normalize_container("map", k_res, v_res), None, None
        return None, "unsupported", tag

    # Step 2: Validate and resolve all candidate types (iterative pruning for transitive exclusions/invalid fields)
    resolved_types = {}
    type_exclusion_reasons = {}  # type_id -> excluded qtype
    type_aliases = set()
    for qtype in sorted(candidate_types):
        language, package, tentry, _ = candidate_types[qtype]
        kind = tentry["kind"]
        type_id = f"{kind}:{qtype}"
        raw_alias = re.sub(r"[^A-Za-z0-9]+", "_", qtype).strip("_")
        type_alias = raw_alias[0].upper() + raw_alias[1:]
        if type_alias.lower() in type_aliases:
            raise ValueError(f"generated type alias collision: {qtype}")

        if kind == "record":
            fields = []
            seen_f = set()
            bad_kind = None
            bad_detail = None
            for f in tentry.get("fields", []):
                fname = f["name"]
                if not re.fullmatch(IDENT, fname) or fname in seen_f:
                    bad_kind = "unsupported"
                    break
                seen_f.add(fname)
                ftag, err_k, err_d = resolve_tag(f["type"], language, package, False)
                if err_k is not None:
                    bad_kind, bad_detail = err_k, err_d
                    break
                fields.append({"name": fname, "type": ftag})
            if bad_kind == "excluded":
                type_exclusion_reasons[type_id] = bad_detail
                continue
            if bad_kind is not None or not fields or len(fields) > 256:
                continue
            type_aliases.add(type_alias.lower())
            resolved_types[type_id] = {
                "kind": "record",
                "language": language,
                "package": package,
                "symbol": tentry["name"],
                "alias": type_alias,
                "fields": fields,
            }
        elif kind == "enum":
            backing = tentry.get("backing", "unit")
            variants = tentry.get("variants", [])
            if backing not in ("unit", "text", "i64") or not variants or len(variants) > 65536:
                continue
            v_out = []
            seen_vn = set()
            seen_vv = set()
            valid = True
            for v in variants:
                vn = v["name"]
                if not re.fullmatch(IDENT, vn) or vn in seen_vn:
                    valid = False
                    break
                seen_vn.add(vn)
                if backing == "unit":
                    v_out.append({"name": vn})
                else:
                    vv = v.get("value")
                    if vv is None or vv in seen_vv:
                        valid = False
                        break
                    seen_vv.add(vv)
                    v_out.append({"name": vn, "value": vv})
            if not valid:
                continue
            type_aliases.add(type_alias.lower())
            resolved_types[type_id] = {
                "kind": "enum",
                "language": language,
                "package": package,
                "symbol": tentry["name"],
                "alias": type_alias,
                "backing": backing,
                "variants": v_out,
            }

    # Prune records whose fields reference types that failed validation or had direct cycles
    changed = True
    while changed:
        changed = False
        for tid in list(resolved_types):
            schema = resolved_types[tid]
            if schema["kind"] == "record":
                for f in schema["fields"]:
                    # Check all nested record:/enum: references inside f["type"]
                    refs = re.findall(r"(?:record|enum):[^,>]+", f["type"])
                    for r in refs:
                        if r in type_exclusion_reasons:
                            type_exclusion_reasons[tid] = type_exclusion_reasons[r]
                            del resolved_types[tid]
                            changed = True
                            break
                        if r not in resolved_types:
                            del resolved_types[tid]
                            changed = True
                            break
                    if tid not in resolved_types:
                        break
                if tid in resolved_types and has_direct_record_cycle(tid, resolved_types, set()):
                    del resolved_types[tid]
                    changed = True

    def check_resolved_type_refs(tag):
        for r in re.findall(r"(?:record|enum):[^,>]+", tag):
            if r in type_exclusion_reasons:
                return "excluded", type_exclusion_reasons[r]
            if r not in resolved_types:
                return "unsupported", r
        return None, None

    # Step 3: Collect and validate exports
    if type(config.get("source_locations", False)) is not bool:
        raise ValueError("source_locations must be a boolean")
    locations = {}
    contextual = []
    exports, diagnostics = [], []
    identities, ids, aliases = set(), set(), set()
    used_types = {}

    for language, package, data, source in raw_sources:
        for declaration in data["declarations"]:
            name = declaration["name"]
            qualified = f"{language}:{package + ':' if package else ''}{name}"
            if any(fnmatchcase(qualified, glob) for glob in exclusions):
                continue
            reason = declaration.get("reason")
            if reason:
                diagnostics.append({"export": qualified, "source": source, "reason": reason})
                continue
            parts = re.split(r"\\|::", name) if language == "php" else name.split("::" if language == "rust" else ".")
            if not all(re.fullmatch(IDENT, part) for part in parts):
                diagnostics.append({"export": qualified, "source": source, "reason": "unsupported identifier spelling"})
                continue

            raw_params = declaration.get("params", [])
            raw_result = declaration.get("result", "unit")
            resolved_params = []
            diag_reason = None
            lang_label = "PHP" if language == "php" else ("Rust" if language == "rust" else "Go")
            for p in raw_params:
                ptag, err_k, err_d = resolve_tag(p, language, package, False)
                if err_k is None:
                    err_k, err_d = check_resolved_type_refs(ptag)
                if err_k == "excluded":
                    diag_reason = f"excluded type dependency: {err_d}"
                    break
                if err_k is not None:
                    diag_reason = f"unsupported {lang_label} parameter type"
                    break
                resolved_params.append(ptag)

            if diag_reason is None:
                resolved_result, err_k, err_d = resolve_tag(raw_result, language, package, True)
                if err_k is None:
                    err_k, err_d = check_resolved_type_refs(resolved_result)
                if err_k == "excluded":
                    diag_reason = f"excluded type dependency: {err_d}"
                elif err_k is not None:
                    diag_reason = f"unsupported {lang_label} {'result' if language == 'go' else 'return'} type"

            if diag_reason is not None:
                diagnostics.append({"export": qualified, "source": source, "reason": diag_reason})
                continue

            if len(resolved_params) > 256 or resolved_result not in TAGS or any(
                arg not in TAGS or arg == "unit" for arg in resolved_params
            ):
                raise ValueError(f"invalid binding signature for {qualified}")
            identity = qualified.lower() if language == "php" else qualified
            if identity in identities:
                raise ValueError(f"duplicate export: {qualified}")

            signature = {"name": qualified, "params": resolved_params, "result": resolved_result}
            if declaration.get("receiver"):
                signature["receiver"] = declaration["receiver"]
            if declaration.get("instance"):
                signature["instance"] = True
            if declaration.get("fallible"):
                signature["fallible"] = True

            ref_types = {}
            for t in [*resolved_params, resolved_result]:
                collect_referenced_types(t, resolved_types, ref_types)
            if ref_types:
                signature["types"] = ref_types
                for tid in ref_types:
                    used_types[tid] = resolved_types[tid]

            digest = hashlib.sha256(canonical(signature)).hexdigest()
            export_id = int(digest[:16], 16) & ((1 << 63) - 1)
            alias = re.sub(r"[^A-Za-z0-9]+", "_", qualified).strip("_")
            if alias.lower() in aliases or export_id == 0 or export_id in ids:
                raise ValueError(f"generated name or export ID collision: {qualified}")
            identities.add(identity)
            ids.add(export_id)
            aliases.add(alias.lower())
            export_record = {
                "name": qualified,
                "params": resolved_params,
                "result": resolved_result,
                **({"receiver": declaration["receiver"]} if declaration.get("receiver") else {}),
                **({"instance": True} if declaration.get("instance") else {}),
                **({"fallible": True} if declaration.get("fallible") else {}),
                "language": language,
                "package": package,
                "symbol": name,
                "alias": alias,
                "id": str(export_id),
                "signature_sha256": digest,
            }
            if config.get("source_locations") and language in ("go", "rust"):
                if not declaration.get("source") or not declaration.get("line"):
                    raise ValueError("rebuild both scanners to enable source locations")
                physical = Path(declaration["source"]).resolve(strict=True)
                relative = physical.relative_to(root).as_posix()
                if not re.fullmatch(r"[A-Za-z0-9 _./+-]+", relative):
                    raise ValueError("unsupported native source path for editor navigation")
                locations[qualified] = (relative, declaration["line"])
            if declaration.get("contextual"):
                contextual.append(qualified)
            exports.append(export_record)

    exports.sort(key=lambda item: item["name"])
    diagnostics.sort(key=lambda item: (item["export"], item["source"], item["reason"]))
    manifest = {"schema": 1, "abi": "1.2", "exports": exports}
    if used_types:
        manifest["types"] = {k: used_types[k] for k in sorted(used_types)}
    codes = config.get("error_codes", {})
    fallible = {entry["name"] for entry in exports if entry.get("fallible") and entry["language"] in ("rust", "go")}
    if (not isinstance(codes, dict) or not codes.keys() <= fallible
            or any(not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", code)
                   for code in codes.values())):
        raise ValueError("error_codes requires discovered fallible native functions and safe uppercase codes")
    if codes:
        manifest["error_codes"] = codes
    manifest["sha256"] = hashlib.sha256(canonical(manifest)).hexdigest()
    result = {"manifest": manifest, "diagnostics": diagnostics}
    if locations:
        result["source_locations"] = locations
    if contextual:
        result["contextual"] = sorted(contextual)
    streams = path.with_suffix(".streams.json")
    if streams.is_file() and streams != path:
        from streams import render, unique
        declarations = json.loads(input_path(root, streams.name).read_text(), object_pairs_hook=unique)
        render(declarations)
        if {int(item["id"]) for item in manifest["exports"]} & {spec[key] for spec in declarations for key in ("open", "pull", "close")}:
            raise ValueError("stream ID conflicts with an ordinary export")
        result["streams"] = declarations
    objects = path.with_suffix(".objects.json")
    if objects.is_file() and objects != path:
        from streams import unique
        from objects import render as object_files
        declarations = json.loads(input_path(root, objects.name).read_text(), object_pairs_hook=unique)
        reserved = {int(e["id"]) for e in exports}
        reserved.update(spec[key] for spec in result.get("streams", []) for key in ("open", "pull", "close"))
        object_files(declarations, reserved)
        result["objects"] = declarations
    return result


def validate_backend(args):
    if args.extension is not None:
        if args.ffi_library is not None or args.ffi_header is not None:
            raise ValueError("select either the extension or the FFI backend")
    elif args.ffi_library is None or args.ffi_header is None:
        raise ValueError("verification requires an extension or both an FFI library and header")


def sarif(diagnostics):
    from urllib.parse import quote

    results = []
    for item in diagnostics:
        name, reason = item["export"], item["reason"]
        source = item["source"]
        hint = "Fix the ignore directive." if "malformed" in reason else (
            "Expose a supported wrapper or explicitly exclude this declaration."
        )
        location = {"logicalLocations": [{"fullyQualifiedName": name}]}
        # Go discovery supplies a package directory, never invent file positions.
        if not name.startswith("go:"):
            location["physicalLocation"] = {"artifactLocation": {"uri": quote(source)}}
        results.append({
            "ruleId": "LB001", "ruleIndex": 0, "level": "warning",
            "message": {"text": f"{source} ({name}) {reason}. {hint}"},
            "locations": [location],
        })
    driver = {"name": "LaraBind", "rules": [{
        "id": "LB001", "shortDescription": {"text": "Declaration omitted from native bindings"},
    }]}
    return {"version": "2.1.0", "runs": [{"tool": {"driver": driver}, "results": results}]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=["streams", "discover", "generate", "build", "setup", "watch", "init", "doctor", "repair", "update", "install", "add", "remove"],
    )
    parser.add_argument("project", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--rust-manifest", type=Path)
    parser.add_argument("--go-module", type=Path)
    parser.add_argument("--php-bootstrap", type=Path)
    parser.add_argument("--extension", type=Path)
    parser.add_argument("--ffi-library", type=Path)
    parser.add_argument("--ffi-header", type=Path)
    parser.add_argument("--release", action="store_true")
    parser.add_argument("--yes", action="store_true", help="confirm initialization or dependency changes")
    for language in ("rust", "go"):
        parser.add_argument("--" + language, choices=["plain", "official", "off"])
    parser.add_argument("--language", choices=["rust", "go"])
    parser.add_argument("--package", help="direct native dependency name")
    parser.add_argument("--version", help="exact Cargo or Go module version for add")
    parser.add_argument("--sarif", action="store_true", help="emit discover warnings as SARIF 2.1.0")
    parser.add_argument("--strict", action="store_true", help="exit 1 on discovery warnings")
    parser.add_argument("--dependencies", action="store_true", help="include resolved dependency inventory in doctor")
    args = parser.parse_args()
    if args.dependencies and args.command != "doctor":
        parser.error("--dependencies requires doctor")
    if args.command != "discover" and (args.sarif or args.strict):
        parser.error("--sarif and --strict require discover")
    edit = args.command in ("add", "remove")
    if edit:
        if not args.language or not args.package or (args.command == "add") != (args.version is not None):
            parser.error("add requires --language --package --version, remove requires --language --package")
    elif any(x is not None for x in (args.language, args.package, args.version)):
        parser.error("--language, --package and --version apply to add and remove")
    maintenance = ("doctor", "repair", "update", "install", "add", "remove")
    if args.command in maintenance:
        if args.command != "doctor" and not args.yes:
            parser.error("dependency changes require --yes")
        if any((
            args.rust, args.go, args.output, args.rust_manifest, args.go_module,
            args.extension, args.php_bootstrap, args.ffi_header, args.ffi_library, args.release,
        )):
            parser.error("dependency commands read native options from setup.json")
        from dependencies import maintain
        from setup import load
        try:
            config, _, _ = load(args.project)
            validate_backend(config)
            print(maintain(args.command, config, scan_project, TAGS, canonical, args))
            return
        except (OSError, KeyError, ValueError, TypeError, subprocess.TimeoutExpired) as error:
            parser.exit(1, f"larabind: {error}\n")
    if args.command == "init":
        if args.output or args.rust_manifest or args.php_bootstrap or args.go_module or args.release:
            parser.error("init takes a new directory, backend and language modes")
        try:
            from wizard import initialize
            validate_backend(args)
            print(initialize(args, scan_project, TAGS, canonical))
            return
        except (EOFError, ValueError, OSError, subprocess.TimeoutExpired) as error:
            parser.exit(1, f"larabind: {error}\n")
    if args.yes or args.rust or args.go:
        parser.error("--yes, --rust and --go apply to init")
    native_options = (
        args.rust_manifest, args.go_module, args.php_bootstrap, args.extension,
        args.ffi_library, args.ffi_header, args.release,
    )
    if args.command == "streams":
        if args.output or any(native_options):
            parser.error("streams writes PHP to stdout and takes only a declaration file")
        from streams import compile_streams
        try:
            sys.stdout.write(compile_streams(args.project))
        except (ValueError, OSError) as error:
            parser.exit(1, f"larabind: {error}\n")
        return
    if args.command in ("generate", "build") and args.output is None:
        parser.error("generate and build require --output")
    if args.command in ("discover", "setup", "watch") and args.output is not None:
        parser.error("discover writes to stdout and setup and watch read output from their settings file")
    if args.command != "build" and any(native_options):
        parser.error("native build flags require the build command")
    try:
        if args.command in ("setup", "watch"):
            from setup import load
            settings = args.project.resolve()
            command = args.command
            args, roots, worker = load(settings)
            args.command = command
        if args.command == "watch":
            from watch import supervise
            validate_backend(args)
            supervise(settings, args, roots, worker, scan_project, TAGS, canonical)
            return
        if args.command in ("build", "setup"):
            validate_backend(args)
        discovery = scan_project(args.project)
        if args.command == "discover":
            report = sarif(discovery["diagnostics"]) if args.sarif else discovery
            sys.stdout.buffer.write(canonical(report))
            if args.strict and discovery["diagnostics"]:
                parser.exit(1)
        elif args.command == "generate":
            from generate import publish
            print(publish(discovery, args.output.resolve(), TAGS, canonical))
        else:
            from build import build
            print(build(discovery, args, TAGS, canonical))
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"larabind: {error}\n")


if __name__ == "__main__":
    main()
