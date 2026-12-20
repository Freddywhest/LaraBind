"""Render typed bindings and ABI descriptors from a LaraBind manifest."""

import hashlib
import re
import json
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent

LEGACY_RICH = {
    "map_text": "TextMap",
    "optional_text": "OptionalText",
    "optional_i64": "Optional",
    "list_i64": "List",
    "list_text": "TextList",
}
LEGACY_FALLIBLE = {"map_text", "optional_text", "list_i64", "list_text"}
RUST_LEGACY_CODEC = {
    "map_text": "text_map",
    "optional_text": "optional_text",
    "optional_i64": "optional",
    "list_i64": "list",
    "list_text": "text_list",
}
NARROW_INTS = {"i8", "i16", "i32", "u8", "u16", "u32"}
FLOATS = {"f32", "f64"}
VARIANT = {"bool": "Bool", "i64": "I64", "f64": "F64", "text": "Text", "bytes": "Bytes", "unit": "Unit"}


def split_top_comma(expr):
    depth = 0
    for idx, ch in enumerate(expr):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif ch == "," and depth == 0:
            return expr[:idx], expr[idx + 1:]
    raise ValueError(f"malformed map tag: {expr}")


def expand_legacy(tag):
    return {
        "optional_i64": "optional<i64>",
        "optional_text": "optional<text>",
        "list_i64": "list<i64>",
        "list_text": "list<text>",
        "map_text": "map<text,text>",
    }.get(tag, tag)


def is_wire_tag(tag):
    return tag.startswith(("optional<", "list<", "map<", "record:", "enum:"))


def php_string(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


# ---------------------------------------------------------------------------
# PHP code generation
# ---------------------------------------------------------------------------

PHP_INT_HINTS = {
    "i8": "int<-128,127>",
    "i16": "int<-32768,32767>",
    "i32": "int<-2147483648,2147483647>",
    "u8": "int<0,255>",
    "u16": "int<0,65535>",
    "u32": "int<0,4294967295>",
}


def php_syntax_type(tag, types):
    if tag == "unit":
        return "void"
    if tag == "bool":
        return "bool"
    if tag == "i64" or tag in NARROW_INTS:
        return "int"
    if tag == "u64":
        return "\\LaraBind\\UInt64"
    if tag in FLOATS:
        return "float"
    if tag in ("text", "bytes"):
        return "string"
    if tag == "instant":
        return "\\DateTimeImmutable"
    if tag == "optional_i64":
        return "?int"
    if tag == "optional_text":
        return "?string"
    if tag in ("list_i64", "list_text", "map_text") or tag.startswith(("list<", "map<")):
        return "array"
    if tag.startswith("optional<") and tag.endswith(">"):
        if expand_legacy(tag[9:-1]).startswith("optional<"):
            return "?\\LaraBind\\Some"
        return "?" + php_syntax_type(tag[9:-1], types)
    if tag.startswith(("record:", "enum:")):
        schema = types[tag]
        return "\\" + schema["symbol"] if schema["language"] == "php" else schema["alias"]
    raise ValueError(f"unsupported PHP type tag: {tag}")


def php_doc_elem(tag, types):
    if tag == "bool":
        return "bool"
    if tag in PHP_INT_HINTS:
        return PHP_INT_HINTS[tag]
    if tag == "i64":
        return "int"
    if tag == "u64":
        return "\\LaraBind\\UInt64"
    if tag in FLOATS:
        return "float"
    if tag in ("text", "bytes"):
        return "string"
    if tag == "instant":
        return "\\DateTimeImmutable"
    if tag == "optional_i64":
        return "?int"
    if tag == "optional_text":
        return "?string"
    if tag == "list_i64":
        return "list<int>"
    if tag == "list_text":
        return "list<string>"
    if tag == "map_text":
        return "array<string,string>"
    if tag.startswith("optional<") and tag.endswith(">"):
        inner = php_doc_elem(tag[9:-1], types)
        if expand_legacy(tag[9:-1]).startswith("optional<"):
            return f"?\\LaraBind\\Some<{inner}>"
        return inner + "|null" if "|" in inner else "?" + inner
    if tag.startswith("list<") and tag.endswith(">"):
        return f"list<{php_doc_elem(tag[5:-1], types)}>"
    if tag.startswith("map<") and tag.endswith(">"):
        k, v = split_top_comma(tag[4:-1])
        k_php = "string" if k == "text" else "int"
        return f"array<{k_php},{php_doc_elem(v, types)}>"
    if tag.startswith(("record:", "enum:")):
        schema = types[tag]
        return "\\" + schema["symbol"] if schema["language"] == "php" else schema["alias"]
    return "mixed"


def php_doc_hint(tag, types):
    if tag in ("map_text", "list_i64", "list_text") or tag in PHP_INT_HINTS or tag.startswith(("list<", "map<")):
        return php_doc_elem(tag, types)
    if tag.startswith("optional<") and tag.endswith(">"):
        inner = tag[9:-1]
        if expand_legacy(inner).startswith("optional<"):
            return php_doc_elem(tag, types)
        if inner in ("map_text", "list_i64", "list_text") or inner in PHP_INT_HINTS or inner.startswith(("list<", "map<")):
            return php_doc_elem(tag, types)
    return None


def php_encode(tag, expr, tags, path, has_types):
    if tag in LEGACY_RICH:
        return f"BindingCodec::encode{LEGACY_RICH[tag]}({expr})"
    if tag in NARROW_INTS:
        return f"BindingCodec::encodeInt({expr}, {php_string(tag)}, {php_string(path)})"
    if tag in FLOATS:
        return f"BindingCodec::encodeFloat({expr}, {php_string(tag)}, {php_string(path)})"
    if tag == "u64":
        return f"BindingCodec::encodeU64({expr})"
    if tag == "instant":
        return f"BindingCodec::encodeInstant({expr})"
    if is_wire_tag(tag):
        types_ref = "Bindings::TYPES" if has_types else "[]"
        return f"BindingCodec::encodeSchema({expr}, {php_string(tag)}, {types_ref}, {php_string(path)})"
    return f"new Value({tags[tag]}, {expr})"


def php_decode(tag, expr, path, has_types):
    if tag in LEGACY_RICH:
        return f"BindingCodec::decode{LEGACY_RICH[tag]}({expr})"
    if tag in NARROW_INTS:
        return f"BindingCodec::decodeInt({expr}, {php_string(tag)}, {php_string(path)})"
    if tag in FLOATS:
        return f"BindingCodec::decodeFloat({expr}, {php_string(tag)}, {php_string(path)})"
    if tag == "u64":
        return f"BindingCodec::decodeU64({expr}, {php_string(path)})"
    if tag == "instant":
        return f"BindingCodec::decodeInstant({expr}, {php_string(path)})"
    if is_wire_tag(tag):
        types_ref = "Bindings::TYPES" if has_types else "[]"
        return f"BindingCodec::decodeSchema({expr}, {php_string(tag)}, {types_ref}, {php_string(path)})"
    return f"{expr}->data"


def php_export_array_literal(types):
    rows = ["["]
    for tid, schema in sorted(types.items()):
        php_cls = "\\" + schema["symbol"] if schema["language"] == "php" else "LaraBind\\Generated\\" + schema["alias"]
        if schema["kind"] == "record":
            fields_lit = ", ".join(
                f"['name' => {php_string(f['name'])}, 'type' => {php_string(f['type'])}]"
                for f in schema["fields"]
            )
            rows.append(
                f"        {php_string(tid)} => ['kind' => 'record', 'php_class' => {php_string(php_cls)}, 'fields' => [{fields_lit}]],"
            )
        else:
            variants_lit = ", ".join(php_string(v["name"]) for v in schema["variants"])
            rows.append(
                f"        {php_string(tid)} => ['kind' => 'enum', 'php_class' => {php_string(php_cls)}, 'variants' => [{variants_lit}]],"
            )
    rows.append("    ]")
    return "\n".join(rows)


def php(entries, types, tags, manifest):
    has_types = bool(types)
    lines = [
        "<?php",
        "declare(strict_types=1);",
        "",
        "namespace LaraBind\\Generated;",
        "",
        "use LaraBind\\Runtime;",
        "use LaraBind\\Value;",
        "use LaraBind\\BindingCodec;",
        "",
        "require_once __DIR__ . '/BindingCodec.php';",
        "",
    ]
    # Emit generated PHP DTO classes and enums for Rust-owned and Go-owned types
    for tid, schema in sorted(types.items()):
        if schema["language"] == "php":
            continue
        alias = schema["alias"]
        if schema["kind"] == "record":
            notes = []
            ctor_params = []
            for f in schema["fields"]:
                hint = php_doc_hint(f["type"], types)
                if hint is not None:
                    notes.append(f"@param {hint} ${f['name']}")
                ctor_params.append(f"public {php_syntax_type(f['type'], types)} ${f['name']}")
            lines.append(f"final readonly class {alias}")
            lines.append("{")
            if notes:
                lines += ["    /**", *["     * " + n for n in notes], "     */"]
            lines.append(f"    public function __construct({', '.join(ctor_params)}) {{}}")
            lines.append("}")
            lines.append("")
        else:
            backing = schema["backing"]
            header = f"enum {alias}" + (": string" if backing == "text" else (": int" if backing == "i64" else ""))
            lines.append(header)
            lines.append("{")
            for v in schema["variants"]:
                if backing == "unit":
                    lines.append(f"    case {v['name']};")
                elif backing == "text":
                    lines.append(f"    case {v['name']} = {php_string(v['value'])};")
                else:
                    lines.append(f"    case {v['name']} = {v['value']};")
            lines.append("}")
            lines.append("")

    lines += [
        "final class Bindings",
        "{",
        f"    public const MANIFEST_SHA256 = '{manifest}';",
    ]
    if has_types:
        lines.append(f"    public const TYPES = {php_export_array_literal(types)};")
    lines.append("    public function __construct(private readonly Runtime $runtime, private readonly int $context) {}")

    for e in entries:
        params = ", ".join(f"{php_syntax_type(t, types)} $p{i}" for i, t in enumerate(e["params"]))
        args = ", ".join(php_encode(t, f"$p{i}", tags, f"$p{i}", has_types) for i, t in enumerate(e["params"]))
        result = e["result"]
        annotations = []
        for i, tag in enumerate(e["params"]):
            hint = php_doc_hint(tag, types)
            if hint is not None:
                annotations.append(f"@param {hint} $p{i}")
        ret_hint = php_doc_hint(result, types) if result != "unit" else None
        if ret_hint is not None:
            annotations.append(f"@return {ret_hint}")
        lines.append("")
        if annotations:
            lines += ["    /**", *["     * " + note for note in annotations], "     */"]
        lines += [
            f'    public function {e["alias"]}({params}): {php_syntax_type(result, types)}',
            "    {",
            f'        $value = $this->runtime->invoke($this->context, {e["id"]}, [{args}]);',
            f'        if ($value->tag !== {tags[result]}) {{',
            "            throw new \\UnexpectedValueException('Unexpected LaraBind binding result tag');",
            "        }",
        ]
        if result != "unit":
            lines.append(f"        return {php_decode(result, '$value', 'result', has_types)};")
        lines.append("    }")

    lines += ["}", "", "function registerPhp(Runtime $runtime, ?\\Closure $resolver = null): void", "{"]
    if any(e.get("instance") for e in entries):
        lines += [
            "    $service = static function (string $class) use ($resolver): object {",
            "        $object = $resolver === null ? new $class() : $resolver($class);",
            "        if (!$object instanceof $class) throw new \\UnexpectedValueException('Invalid service type.');",
            "        return $object;",
            "    };",
        ]
    for e in entries:
        if e["language"] != "php":
            continue
        args = ", ".join(php_decode(t, f"$args[{i}]", f"$p{i}", has_types) for i, t in enumerate(e["params"]))
        params = ", ".join(str(tags[t]) for t in e["params"])
        call = f'\\{e["symbol"]}({args})'
        capture = ""
        if e.get("instance"):
            owner, method = e["symbol"].split("::")
            call = f'$service(\\{owner}::class)->{method}({args})'
            capture = " use ($service)"
        result = e["result"]
        lines.append(f'    $runtime->register({e["id"]}, {php_string(e["name"])}, [{params}], {tags[result]},')
        if result == "unit":
            lines.append(
                f"        static function (int $context, array $args){capture}: Value {{ {call}; return new Value(0, null); }});"
            )
        else:
            encoded = php_encode(result, call, tags, "result", has_types)
            lines.append(f"        static fn (int $context, array $args): Value => {encoded});")
    lines.append("}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Rust code generation
# ---------------------------------------------------------------------------

def rust_type(tag, types, for_export=False):
    if tag == "unit":
        return "()"
    if tag in ("bool", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "f32", "f64"):
        return tag
    if tag == "text":
        return "String"
    if tag == "bytes":
        return "Vec<u8>"
    if tag == "instant":
        return "pb::binding::Timestamp"
    if tag == "optional_i64":
        return "Option<i64>"
    if tag == "optional_text":
        return "Option<String>"
    if tag == "list_i64":
        return "Vec<i64>"
    if tag == "list_text":
        return "Vec<String>"
    if tag == "map_text":
        return "std::collections::BTreeMap<String, String>"
    if tag.startswith("optional<") and tag.endswith(">"):
        return f"Option<{rust_type(tag[9:-1], types, for_export)}>"
    if tag.startswith("list<") and tag.endswith(">"):
        return f"Vec<{rust_type(tag[5:-1], types, for_export)}>"
    if tag.startswith("map<") and tag.endswith(">"):
        k, v = split_top_comma(tag[4:-1])
        k_rs = "String" if k == "text" else "i64"
        return f"std::collections::BTreeMap<{k_rs}, {rust_type(v, types, for_export)}>"
    if tag.startswith(("record:", "enum:")):
        schema = types[tag]
        if for_export and schema["language"] == "rust":
            return f"crate::{schema['symbol']}"
        return schema["alias"]
    raise ValueError(f"unsupported Rust type tag: {tag}")


def rust_wire_write(tag, types, w, val, path, depth, prefix):
    tag = expand_legacy(tag)
    if tag in ("bool", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "f32", "f64", "instant"):
        return f"{w}.write_{tag}(*{val}, {path}, {depth})"
    if tag == "text":
        return f"{w}.write_text(({val}).as_str(), {path}, {depth})"
    if tag == "bytes":
        return f"{w}.write_bytes(({val}).as_slice(), {path}, {depth})"
    if tag.startswith("optional<") and tag.endswith(">"):
        inner = rust_wire_write(tag[9:-1], types, "w", "item", "p", "d", prefix)
        return f"{w}.write_optional({val}, {path}, {depth}, |w, item, p, d| {inner})"
    if tag.startswith("list<") and tag.endswith(">"):
        inner = rust_wire_write(tag[5:-1], types, "w", "item", "p", "d", prefix)
        return f"{w}.write_list(({val}).as_slice(), {path}, {depth}, |w, item, p, d| {inner})"
    if tag.startswith("map<") and tag.endswith(">"):
        k, v = split_top_comma(tag[4:-1])
        inner = rust_wire_write(v, types, "w", "item", "p", "d", prefix)
        fn = "write_text_map" if k == "text" else "write_i64_map"
        return f"{w}.{fn}({val}, {path}, {depth}, |w, item, p, d| {inner})"
    if tag.startswith(("record:", "enum:")):
        alias = types[tag]["alias"]
        return f"{prefix}_write_{alias}({w}, {val}, {path}, {depth})"
    raise ValueError(f"unsupported Rust wire write tag: {tag}")


def rust_wire_read(tag, types, r, path, depth, prefix):
    tag = expand_legacy(tag)
    if tag in ("bool", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "f32", "f64", "text", "bytes", "instant"):
        return f"{r}.read_{tag}({path}, {depth})"
    if tag.startswith("optional<") and tag.endswith(">"):
        inner = rust_wire_read(tag[9:-1], types, "r", "p", "d", prefix)
        return f"{r}.read_optional({path}, {depth}, |r, p, d| {inner})"
    if tag.startswith("list<") and tag.endswith(">"):
        inner = rust_wire_read(tag[5:-1], types, "r", "p", "d", prefix)
        return f"{r}.read_list({path}, {depth}, |r, p, d| {inner})"
    if tag.startswith("map<") and tag.endswith(">"):
        k, v = split_top_comma(tag[4:-1])
        inner = rust_wire_read(v, types, "r", "p", "d", prefix)
        fn = "read_text_map" if k == "text" else "read_i64_map"
        return f"{r}.{fn}({path}, {depth}, |r, p, d| {inner})"
    if tag.startswith(("record:", "enum:")):
        alias = types[tag]["alias"]
        return f"{prefix}_read_{alias}({r}, {path}, {depth})"
    raise ValueError(f"unsupported Rust wire read tag: {tag}")


def direct_targets(tag):
    """Records stored inline by value (directly or through one optional)."""
    if tag.startswith("record:"):
        return [tag]
    if tag.startswith("optional<record:") and tag.endswith(">"):
        return [tag[9:-1]]
    return []


def record_reaches(start, goal, types, seen=None):
    seen = seen if seen is not None else set()
    if start in seen:
        return False
    seen.add(start)
    for f in types[start]["fields"]:
        for t in direct_targets(f["type"]):
            if t == goal or record_reaches(t, goal, types, seen):
                return True
    return False


def needs_box(owner, field_type, types):
    return field_type.startswith("optional<record:") and record_reaches(field_type[9:-1], owner, types)


def rust_emit_type_helpers(type_ids, types, prefix, for_export):
    out = []
    for tid in sorted(type_ids):
        schema = types[tid]
        alias = schema["alias"]
        target_ty = rust_type(tid, types, for_export=for_export)
        if not (for_export and schema["language"] == "rust"):
            if schema["kind"] == "record":
                # Mirror the original PHP/Go field spelling in generated proxies.
                out.append("#[allow(dead_code, non_camel_case_types, non_snake_case)]")
                out.append("#[derive(Clone, Debug, PartialEq)]")
                out.append(f"pub struct {alias} {{")
                for f in schema["fields"]:
                    rt = rust_type(f["type"], types, for_export=for_export)
                    if needs_box(tid, f["type"], types):
                        rt = f"Option<Box<{rt[7:-1]}>>"
                    out.append(f"    pub {f['name']}: {rt},")
                out.append("}")
                out.append("")
            else:
                out.append("#[allow(dead_code, non_camel_case_types)]")
                out.append("#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]")
                out.append(f"pub enum {alias} {{")
                for v in schema["variants"]:
                    out.append(f"    {v['name']},")
                out.append("}")
                out.append("")

        out.append("#[allow(dead_code, non_snake_case)]")
        out.append(
            f"fn {prefix}_write_{alias}(w: &mut pb::binding::WireWriter, v: &{target_ty}, path: &str, depth: usize) -> Result<(), pb::binding::BindingError> {{"
        )
        if schema["kind"] == "record":
            out.append("    pb::binding::WireWriter::check_record_depth(path, depth)?;")
            for f in schema["fields"]:
                fname = f["name"]
                out.append(f'    let fp_{fname} = format!("{{path}}.{fname}");')
                expr = rust_wire_write(f["type"], types, "w", f"&v.{fname}", f"&fp_{fname}", "depth + 1", prefix)
                out.append(f"    {expr}?;")
            out.append("    Ok(())")
        else:
            out.append("    let idx: u32 = match v {")
            for idx, v in enumerate(schema["variants"]):
                out.append(f"        {target_ty}::{v['name']} => {idx},")
            out.append("    };")
            out.append("    w.write_enum(idx, path, depth)")
        out.append("}")
        out.append("")

        out.append("#[allow(dead_code, non_snake_case)]")
        out.append(
            f"fn {prefix}_read_{alias}(r: &mut pb::binding::WireReader<'_>, path: &str, depth: usize) -> Result<{target_ty}, pb::binding::BindingError> {{"
        )
        if schema["kind"] == "record":
            out.append("    pb::binding::WireReader::check_depth(depth, path)?;")
            for f in schema["fields"]:
                fname = f["name"]
                out.append(f'    let fp_{fname} = format!("{{path}}.{fname}");')
                expr = rust_wire_read(f["type"], types, "r", f"&fp_{fname}", "depth + 1", prefix)
                boxed = ".map(Box::new)" if needs_box(tid, f["type"], types) else ""
                out.append(f"    let f_{fname} = {expr}?{boxed};")
            ctor_fields = ", ".join(f"{f['name']}: f_{f['name']}" for f in schema["fields"])
            out.append(f"    Ok({target_ty} {{ {ctor_fields} }})")
        else:
            count = len(schema["variants"])
            out.append(f"    match r.read_enum({count}, path, depth)? {{")
            for idx, v in enumerate(schema["variants"]):
                out.append(f"        {idx} => Ok({target_ty}::{v['name']}),")
            out.append("        _ => Err(pb::binding::BindingError::unexpected()),")
            out.append("    }")
        out.append("}")
        out.append("")
    return out


def rust_top_encode(tag, val_expr, path_lit, types, prefix, provider=False):
    q = "" if provider else "?"
    if tag == "optional_i64":
        return f"pb::binding::encode_optional({val_expr})", False
    if tag in LEGACY_FALLIBLE:
        return f"pb::binding::encode_{RUST_LEGACY_CODEC[tag]}({val_expr}){q}", True
    if tag in NARROW_INTS:
        return f"pb::binding::encode_{tag}({val_expr})", False
    if tag == "u64":
        return f"pb::binding::encode_u64({val_expr})", False
    if tag in FLOATS:
        return f'pb::binding::encode_{tag}({val_expr}, "{path_lit}"){q}', True
    if tag == "instant":
        return f'pb::binding::encode_instant({val_expr}, "{path_lit}"){q}', True
    if is_wire_tag(tag):
        body = rust_wire_write(tag, types, "w", "&__val", f'"{path_lit}"', "0", prefix)
        return f"{{ let __val = {val_expr}; pb::binding::encode_wire(|w| {body}) }}{q}", True
    return f"Scalar::{VARIANT[tag]}({val_expr})", False


def rust_top_decode(tag, scalar_expr, path_lit, types, prefix):
    if tag in LEGACY_RICH:
        return f"pb::binding::decode_{RUST_LEGACY_CODEC[tag]}({scalar_expr})"
    if tag in NARROW_INTS:
        return f'pb::binding::decode_{tag}({scalar_expr}, "{path_lit}")'
    if tag == "u64":
        return f'pb::binding::decode_u64({scalar_expr}, "{path_lit}")'
    if tag in FLOATS:
        return f'pb::binding::decode_{tag}({scalar_expr}, "{path_lit}")'
    if tag == "instant":
        return f'pb::binding::decode_instant({scalar_expr}, "{path_lit}")'
    if is_wire_tag(tag):
        body = rust_wire_read(tag, types, "r", f'"{path_lit}"', "0", prefix)
        return f'pb::binding::decode_wire({scalar_expr}, "{path_lit}", |r| {body})'
    return None


def collect_tag_types(tag, types, out):
    if tag.startswith("optional<") and tag.endswith(">"):
        collect_tag_types(tag[9:-1], types, out)
    elif tag.startswith("list<") and tag.endswith(">"):
        collect_tag_types(tag[5:-1], types, out)
    elif tag.startswith("map<") and tag.endswith(">"):
        _, v = split_top_comma(tag[4:-1])
        collect_tag_types(v, types, out)
    elif tag.startswith(("record:", "enum:")) and tag not in out:
        out.add(tag)
        if types[tag]["kind"] == "record":
            for f in types[tag]["fields"]:
                collect_tag_types(f["type"], types, out)


def service_names(entries):
    """Unique, language-qualified short imports. Preserve every original alias."""
    result = {}
    for entry in entries:
        parts = re.split(r"::|\\|\.", entry["symbol"])
        owner = parts[-2] if len(parts) > 1 else entry["package"].split("/")[-1]
        def words(name):
            return re.findall(r"[a-zA-Z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name))
        module = "_".join(w.lower() for w in words(owner)) or "app"
        method = "_".join(w.lower() for w in words(parts[-1])) or "call"
        language = entry["language"]
        key = (language, module, method)
        result[key] = entry if key not in result else None
    return {key: entry for key, entry in result.items() if entry is not None}


def rust_service_imports(entries):
    groups = {}
    for (language, module, method), entry in service_names(entries).items():
        # Prefix modules and use raw identifiers for Rust keywords.
        if method[0].isdigit() or method in ("self", "super", "crate"):
            method = "call_" + method
        groups.setdefault(language + "_" + module, []).append((method, entry["alias"]))
    lines = []
    for group, methods in sorted(groups.items()):
        if group in {e["alias"] for e in entries}:
            continue
        lines += ["#[allow(unused_imports)]", f"pub mod {group} {{"]
        lines.extend(f"    pub use super::{alias} as r#{method};" for method, alias in methods)
        lines.append("}")
    return lines


def go_service_imports(entries, types, packages):
    groups = {}
    for (language, module, method), entry in service_names(entries).items():
        group = language.title() + module.title().replace("_", "")
        name = method.title().replace("_", "")
        if name[0].isdigit():
            name = "Call" + name
        groups.setdefault(group, []).append((name, entry))
    lines = []
    for group, methods in sorted(groups.items()):
        if len({name for name, _ in methods}) != len(methods):
            continue
        lines += [f"type service{group} struct {{ client Bindings }}",
                  f"func (b Bindings) {group}() service{group} {{ return service{group}{{b}} }}"]
        for name, entry in methods:
            alias = entry["alias"][0].upper() + entry["alias"][1:]
            params = ", ".join(f"p{i} {go_type(tag, types, packages, False)}" for i, tag in enumerate(entry["params"]))
            args = ", ".join(f"p{i}" for i in range(len(entry["params"])))
            result = entry["result"]
            ret = "error" if result == "unit" else f"({go_type(result, types, packages, False)}, error)"
            lines += [f"func (s service{group}) {name}({params}) {ret} {{",
                      f"    return s.client.{alias}({args})", "}"]
    return lines


def rust(entries, types, tags, manifest, limit=None):
    lines = [
        "use larabind_rust_adapter as pb;",
        "use pb::binding::{BindingError, Scalar};",
        "",
    ]
    lines += rust_emit_type_helpers(set(types.keys()), types, "__lb_imp", for_export=False)
    for e in entries:
        params = "".join(f", p{i}: {rust_type(t, types, False)}" for i, t in enumerate(e["params"]))
        arg_exprs = [rust_top_encode(t, f"p{i}", f"$p{i}", types, "__lb_imp", provider=False)[0] for i, t in enumerate(e["params"])]
        args = ", ".join(arg_exprs)
        result = e["result"]
        lines += [
            "#[allow(non_snake_case)]",
            f'pub fn {e["alias"]}(call: &pb::Call<\'_>{params}) -> Result<{rust_type(result, types, False)}, BindingError> {{',
        ]
        invocation = f'call.request({e["id"]}, &[{args}])?'
        decoded = rust_top_decode(result, invocation, "result", types, "__lb_imp")
        if decoded is not None:
            lines.append(f"    {decoded}")
        else:
            variant, value = ("Unit", "()") if result == "unit" else (f"{VARIANT[result]}(value)", "value")
            lines += [
                f"    match {invocation} {{",
                f"        Scalar::{variant} => Ok({value}),",
                "        _ => Err(BindingError::unexpected()),",
                "    }",
            ]
        lines += ["}", ""]
    lines += rust_service_imports(entries)
    imports = "\n".join(lines)

    exports = [e for e in entries if e["language"] == "rust"]
    export_type_ids = set()
    for e in exports:
        for t in [*e["params"], e["result"]]:
            collect_tag_types(t, types, export_type_ids)

    lines = ["use larabind_rust_adapter as pb;", "use pb::binding::Scalar;", "use std::ffi::c_void;", ""]
    lines += rust_emit_type_helpers(export_type_ids, types, "__lb_exp", for_export=True)
    lines += [
        "#[unsafe(no_mangle)]",
        'pub extern "C" fn polybind_manifest_v1() -> *const u8 {',
        f'    b"{manifest}".as_ptr()',
        "}",
        "",
        "/// Register the generated application exports.",
        "///",
        "/// # Safety",
        "/// Use the live engine and module table supplied by LaraBind.",
        "#[unsafe(no_mangle)]",
        'pub unsafe extern "C" fn polybind_register_v1(engine: *mut pb::Engine, api: *const pb::Api) -> pb::Status {',
    ]
    if limit is not None:
        lines += [
            "    static READY: std::sync::OnceLock<bool> = std::sync::OnceLock::new();",
            f"    if !*READY.get_or_init(|| pb::parallel::set_worker_limit({limit}).is_ok()) {{",
            "        return pb::EXECUTION_FAILED;",
            "    }",
        ]
    lines += [
        "    let exports = [",
    ]
    for i, e in enumerate(exports):
        lines += [
            f'        pb::Export {{ id: {e["id"]}, name: pb::Span::borrowed(b"{e["name"]}"),',
            f'            tags: TAGS_{i}.as_ptr(), count: {len(e["params"])}, result: {tags[e["result"]]},',
            f"            reserved: 0, entry: export_{i} }},",
        ]
    lines += ["    ];", "    unsafe { pb::register(engine, api, &exports) }", "}", ""]
    for i, e in enumerate(exports):
        params = ", ".join(str(tags[t]) for t in e["params"])
        lines.append(f"static TAGS_{i}: [u32; {len(e['params'])}] = [{params}];")
        args = ", ".join(f"p{j}" for j, _ in enumerate(e["params"]))
        result = e["result"]
        lines += [
            f'unsafe extern "C" fn export_{i}(state: *mut c_void, engine: *mut pb::Engine, scope: u64,',
            "    args: *const pb::Value, count: usize, sink: *mut c_void, emit: pb::Emit, error: pb::Error) -> pb::Status {",
            "    unsafe { pb::dispatch(state, engine, scope, args, count, sink, emit, error, |call, "
            + ("args" if e["params"] else "_args")
            + "| {",
        ]
        for j, tag in enumerate(e["params"]):
            decoded = rust_top_decode(tag, "raw", f"$p{j}", types, "__lb_exp")
            if decoded is not None:
                lines += [
                    f"        let Ok(raw) = Scalar::copy_from(&args[{j}]) else {{ return pb::INVALID; }};",
                    f"        let p{j} = match {decoded} {{",
                    "            Ok(v) => v,",
                    "            Err(err) => return call.emit_binding_error(&err),",
                    "        };",
                ]
            else:
                lines += [
                    f"        let Ok(Scalar::{VARIANT[tag]}(p{j})) = Scalar::copy_from(&args[{j}]) else {{",
                    "            return pb::INVALID;",
                    "        };",
                ]
        if e.get("contextual"):
            args = "call" + (", " + args if args else "")
        if e.get("receiver") == "borrow":
            args = "&" + args
        invoke = f'crate::{e["symbol"]}({args})'
        if e.get("fallible"):
            lines += [
                f"        let Ok(output) = {invoke} else {{",
                "            return call.emit_binding_error(&pb::binding::BindingError {",
                '                status: pb::EXECUTION_FAILED, language: "rust".into(),',
                f'                code: "{e.get("public_error", "RESULT_ERR")}".into(), message: "Rust export returned an error".into(),',
                "            });",
                "        };",
            ]
            invoke = "output"
        if result == "unit":
            lines.append(f"        let () = {invoke};")
            lines.append("        call.emit_scalar(&Scalar::Unit)")
        else:
            encoded, fallible_enc = rust_top_encode(result, invoke, "result", types, "__lb_exp", provider=True)
            if fallible_enc:
                lines += [
                    f"        match {encoded} {{",
                    "            Ok(value) => call.emit_scalar(&value),",
                    "            Err(err) => call.emit_binding_error(&err),",
                    "        }",
                ]
            else:
                lines.append(f"        call.emit_scalar(&{encoded})")
        lines += ["    }) }", "}", ""]
    return imports, "\n".join(lines)


# ---------------------------------------------------------------------------
# Go code generation
# ---------------------------------------------------------------------------

GO_PRIM = {
    "bool": "bool",
    "i8": "int8",
    "i16": "int16",
    "i32": "int32",
    "i64": "int64",
    "u8": "uint8",
    "u16": "uint16",
    "u32": "uint32",
    "u64": "uint64",
    "f32": "float32",
    "f64": "float64",
    "text": "string",
    "bytes": "[]byte",
    "instant": "time.Time",
    "optional_i64": "*int64",
    "optional_text": "*string",
    "list_i64": "[]int64",
    "list_text": "[]string",
    "map_text": "map[string]string",
}

GO_CODEC_NAME = {
    "i8": "Int8",
    "i16": "Int16",
    "i32": "Int32",
    "i64": "Int64",
    "u8": "Uint8",
    "u16": "Uint16",
    "u32": "Uint32",
    "u64": "Uint64",
    "f32": "Float32",
    "f64": "Float64",
    "bool": "Bool",
    "text": "Text",
    "bytes": "Bytes",
    "instant": "Instant",
}


def go_field_names(fields, native_go=False):
    if native_go:
        return [f["name"] for f in fields]
    used = set()
    out = []
    for f in fields:
        raw = f["name"]
        cand = ("F" + raw) if raw[0] == "_" else (raw[0].upper() + raw[1:])
        base = cand
        idx = 2
        while cand in used:
            cand = f"{base}_{idx}"
            idx += 1
        used.add(cand)
        out.append(cand)
    return out


def go_type(tag, types, packages=None, for_export=False):
    if tag in GO_PRIM:
        return GO_PRIM[tag]
    if tag.startswith("optional<") and tag.endswith(">"):
        return "*" + go_type(tag[9:-1], types, packages, for_export)
    if tag.startswith("list<") and tag.endswith(">"):
        return "[]" + go_type(tag[5:-1], types, packages, for_export)
    if tag.startswith("map<") and tag.endswith(">"):
        k, v = split_top_comma(tag[4:-1])
        k_go = "string" if k == "text" else "int64"
        return f"map[{k_go}]{go_type(v, types, packages, for_export)}"
    if tag.startswith(("record:", "enum:")):
        schema = types[tag]
        if for_export and schema["language"] == "go":
            return f"{packages[schema['package']]}.{schema['symbol']}"
        return schema["alias"]
    raise ValueError(f"unsupported Go type tag: {tag}")


def go_zero(tag, types, packages=None, for_export=False):
    if tag == "bool":
        return "false"
    if tag in NARROW_INTS or tag in ("i64", "u64") or tag in FLOATS:
        return "0"
    if tag == "text":
        return '""'
    if tag == "instant":
        return "time.Time{}"
    if tag in ("bytes", "optional_i64", "optional_text", "list_i64", "list_text", "map_text") or tag.startswith(
        ("optional<", "list<", "map<")
    ):
        return "nil"
    if tag.startswith("record:"):
        return f"{go_type(tag, types, packages, for_export)}{{}}"
    if tag.startswith("enum:"):
        gt = go_type(tag, types, packages, for_export)
        backing = types[tag]["backing"]
        return f'{gt}("")' if backing in ("unit", "text") else f"{gt}(0)"
    raise ValueError(f"unsupported Go zero tag: {tag}")


def tag_uses_instant(tag, types, seen=None):
    if seen is None:
        seen = set()
    if tag == "instant":
        return True
    if tag.startswith("optional<") and tag.endswith(">"):
        return tag_uses_instant(tag[9:-1], types, seen)
    if tag.startswith("list<") and tag.endswith(">"):
        return tag_uses_instant(tag[5:-1], types, seen)
    if tag.startswith("map<") and tag.endswith(">"):
        _, v = split_top_comma(tag[4:-1])
        return tag_uses_instant(v, types, seen)
    if tag.startswith("record:") and tag not in seen:
        seen.add(tag)
        return any(tag_uses_instant(f["type"], types, seen) for f in types[tag]["fields"])
    return False


def tag_uses_optional_record(tag, types, seen=None):
    if seen is None:
        seen = set()
    if tag.startswith("optional<") and tag.endswith(">"):
        inner = tag[9:-1]
        if inner.startswith("record:"):
            return True
        return tag_uses_optional_record(inner, types, seen)
    if tag.startswith("list<") and tag.endswith(">"):
        return tag_uses_optional_record(tag[5:-1], types, seen)
    if tag.startswith("map<") and tag.endswith(">"):
        _, v = split_top_comma(tag[4:-1])
        return tag_uses_optional_record(v, types, seen)
    if tag.startswith("record:") and tag not in seen:
        seen.add(tag)
        return any(tag_uses_optional_record(f["type"], types, seen) for f in types[tag]["fields"])
    return False


def go_wire_write(tag, types, w, val, path, depth, prefix, packages, for_export):
    tag = expand_legacy(tag)
    if tag in GO_CODEC_NAME:
        return f"{w}.Write{GO_CODEC_NAME[tag]}({val}, {path}, {depth})"
    if tag.startswith("optional<") and tag.endswith(">"):
        inner_tag = tag[9:-1]
        inner_go = go_type(inner_tag, types, packages, for_export)
        inner_expr = go_wire_write(inner_tag, types, "w", "item", "p", "d", prefix, packages, for_export)
        if inner_tag.startswith("record:"):
            return (
                f"func() error {{ "
                f"if {val} != nil {{ "
                f"ptr := uintptr(unsafe.Pointer({val})); "
                f"if err := {w}.EnterPtr(ptr, {path}); err != nil {{ return err }}; "
                f"defer {w}.LeavePtr(ptr) "
                f"}}; "
                f"return binding.WriteOptional({w}, {val}, {path}, {depth}, func(w *binding.WireWriter, item {inner_go}, p string, d int) error {{ return {inner_expr} }}) "
                f"}}()"
            )
        return f"binding.WriteOptional({w}, {val}, {path}, {depth}, func(w *binding.WireWriter, item {inner_go}, p string, d int) error {{ return {inner_expr} }})"
    if tag.startswith("list<") and tag.endswith(">"):
        inner_tag = tag[5:-1]
        inner_go = go_type(inner_tag, types, packages, for_export)
        inner_expr = go_wire_write(inner_tag, types, "w", "item", "p", "d", prefix, packages, for_export)
        return f"binding.WriteList({w}, {val}, {path}, {depth}, func(w *binding.WireWriter, item {inner_go}, p string, d int) error {{ return {inner_expr} }})"
    if tag.startswith("map<") and tag.endswith(">"):
        k, v = split_top_comma(tag[4:-1])
        v_go = go_type(v, types, packages, for_export)
        inner_expr = go_wire_write(v, types, "w", "item", "p", "d", prefix, packages, for_export)
        fn = "WriteTextMap" if k == "text" else "WriteI64Map"
        return f"binding.{fn}({w}, {val}, {path}, {depth}, func(w *binding.WireWriter, item {v_go}, p string, d int) error {{ return {inner_expr} }})"
    if tag.startswith(("record:", "enum:")):
        alias = types[tag]["alias"]
        return f"{prefix}Write_{alias}({w}, {val}, {path}, {depth})"
    raise ValueError(f"unsupported Go wire write tag: {tag}")


def go_wire_read(tag, types, r, path, depth, prefix, packages, for_export):
    tag = expand_legacy(tag)
    if tag in GO_CODEC_NAME:
        return f"{r}.Read{GO_CODEC_NAME[tag]}({path}, {depth})"
    if tag.startswith("optional<") and tag.endswith(">"):
        inner_tag = tag[9:-1]
        inner_go = go_type(inner_tag, types, packages, for_export)
        inner_expr = go_wire_read(inner_tag, types, "r", "p", "d", prefix, packages, for_export)
        return f"binding.ReadOptional({r}, {path}, {depth}, func(r *binding.WireReader, p string, d int) ({inner_go}, error) {{ return {inner_expr} }})"
    if tag.startswith("list<") and tag.endswith(">"):
        inner_tag = tag[5:-1]
        inner_go = go_type(inner_tag, types, packages, for_export)
        inner_expr = go_wire_read(inner_tag, types, "r", "p", "d", prefix, packages, for_export)
        return f"binding.ReadList({r}, {path}, {depth}, func(r *binding.WireReader, p string, d int) ({inner_go}, error) {{ return {inner_expr} }})"
    if tag.startswith("map<") and tag.endswith(">"):
        k, v = split_top_comma(tag[4:-1])
        v_go = go_type(v, types, packages, for_export)
        inner_expr = go_wire_read(v, types, "r", "p", "d", prefix, packages, for_export)
        fn = "ReadTextMap" if k == "text" else "ReadI64Map"
        return f"binding.{fn}({r}, {path}, {depth}, func(r *binding.WireReader, p string, d int) ({v_go}, error) {{ return {inner_expr} }})"
    if tag.startswith(("record:", "enum:")):
        alias = types[tag]["alias"]
        return f"{prefix}Read_{alias}({r}, {path}, {depth})"
    raise ValueError(f"unsupported Go wire read tag: {tag}")


def go_emit_type_helpers(type_ids, types, prefix, packages, for_export):
    out = []
    for tid in sorted(type_ids):
        schema = types[tid]
        alias = schema["alias"]
        native_go = for_export and schema["language"] == "go"
        target_ty = go_type(tid, types, packages, for_export)

        if not native_go:
            if schema["kind"] == "record":
                fnames = go_field_names(schema["fields"], native_go=False)
                out.append(f"type {alias} struct {{")
                for fn, f in zip(fnames, schema["fields"]):
                    out.append(f"    {fn} {go_type(f['type'], types, packages, for_export)}")
                out.append("}")
                out.append("")
            else:
                backing = schema["backing"]
                base_go = "int64" if backing == "i64" else "string"
                out.append(f"type {alias} {base_go}")
                out.append("const (")
                for v in schema["variants"]:
                    lit = json.dumps(v["name"]) if backing == "unit" else (json.dumps(v["value"]) if backing == "text" else str(v["value"]))
                    out.append(f"    {alias}_{v['name']} {alias} = {lit}")
                out.append(")")
                out.append("")

        out.append(f"func {prefix}Write_{alias}(w *binding.WireWriter, v {target_ty}, path string, depth int) error {{")
        if schema["kind"] == "record":
            fnames = go_field_names(schema["fields"], native_go=native_go)
            out.append("    if err := w.CheckRecordDepth(path, depth); err != nil { return err }")
            for fn, f in zip(fnames, schema["fields"]):
                expr = go_wire_write(
                    f["type"], types, "w", f"v.{fn}", f'path + ".{f["name"]}"', "depth + 1", prefix, packages, for_export
                )
                out.append(f"    if err := {expr}; err != nil {{ return err }}")
            out.append("    return nil")
        else:
            backing = schema["backing"]
            out.append("    switch v {")
            for idx, v in enumerate(schema["variants"]):
                if native_go:
                    lit = json.dumps(v["value"]) if backing == "text" else str(v["value"])
                    out.append(f"    case {target_ty}({lit}):")
                else:
                    out.append(f"    case {alias}_{v['name']}:")
                out.append(f"        return w.WriteEnum({idx}, path, depth)")
            out.append("    default:")
            out.append('        return binding.ConversionError(path, "unknown enum variant")')
            out.append("    }")
        out.append("}")
        out.append("")

        out.append(f"func {prefix}Read_{alias}(r *binding.WireReader, path string, depth int) ({target_ty}, error) {{")
        zero_val = go_zero(tid, types, packages, for_export)
        if schema["kind"] == "record":
            fnames = go_field_names(schema["fields"], native_go=native_go)
            out.append(f"    if err := r.CheckRecordDepth(path, depth); err != nil {{ return {zero_val}, err }}")
            out.append(f"    var out {target_ty}")
            for i, (fn, f) in enumerate(zip(fnames, schema["fields"])):
                expr = go_wire_read(
                    f["type"], types, "r", f'path + ".{f["name"]}"', "depth + 1", prefix, packages, for_export
                )
                out.append(f"    f{i}, err := {expr}")
                out.append(f"    if err != nil {{ return {zero_val}, err }}")
                out.append(f"    out.{fn} = f{i}")
            out.append("    return out, nil")
        else:
            backing = schema["backing"]
            count = len(schema["variants"])
            out.append(f"    idx, err := r.ReadEnum({count}, path, depth)")
            out.append(f"    if err != nil {{ return {zero_val}, err }}")
            out.append("    switch idx {")
            for idx, v in enumerate(schema["variants"]):
                if native_go:
                    lit = json.dumps(v["value"]) if backing == "text" else str(v["value"])
                    out.append(f"    case {idx}: return {target_ty}({lit}), nil")
                else:
                    out.append(f"    case {idx}: return {alias}_{v['name']}, nil")
            out.append("    default:")
            out.append(f'        return {zero_val}, binding.ConversionError(path, "unknown enum discriminant")')
            out.append("    }")
        out.append("}")
        out.append("")
    return out


def go_uses_binding_pkg(tag):
    return (
        tag in LEGACY_RICH
        or tag in NARROW_INTS
        or tag in FLOATS
        or tag in ("u64", "instant")
        or is_wire_tag(tag)
    )


def go_bindings(entries, types, tags, manifest, limit=None):
    exports = [e for e in entries if e["language"] == "go"]
    export_type_ids = set()
    for e in exports:
        for t in [*e["params"], e["result"]]:
            collect_tag_types(t, types, export_type_ids)

    go_pkgs = {e["package"] for e in exports} | {
        types[tid]["package"] for tid in export_type_ids if types[tid]["language"] == "go"
    }
    packages = {p: f"app{i}" for i, p in enumerate(sorted(go_pkgs))}

    # --- go/imports/imports.go ---
    imp_need_time = any(
        tag_uses_instant(t, types) for e in entries for t in [*e["params"], e["result"]]
    ) or any(tag_uses_instant(tid, types) for tid in types)
    imp_need_unsafe = any(
        tag_uses_optional_record(t, types) for e in entries for t in [*e["params"], e["result"]]
    ) or any(tag_uses_optional_record(tid, types) for tid in types)

    lines = ["package bindings", ""]
    if imp_need_time:
        lines.append('import "time"')
    if imp_need_unsafe:
        lines.append('import "unsafe"')
    lines += [
        'import "larabind.local/go-adapter/binding"',
        "",
        *(["var _ time.Time"] if imp_need_time else []),
        *(["var _ unsafe.Pointer"] if imp_need_unsafe else []),
        "type Bindings struct { call binding.Invoker }",
        "",
        "func New(call binding.Invoker) Bindings { return Bindings{call: call} }",
        "",
        "func unexpected() error {",
        '    return &binding.Failure{Status: 1, Language: "go", Code: "SIGNATURE", Message: "unexpected LaraBind binding result"}',
        "}",
        "",
    ]
    lines += go_emit_type_helpers(set(types.keys()), types, "imp", packages, for_export=False)

    for e in entries:
        name = e["alias"][0].upper() + e["alias"][1:]
        params = ", ".join(f"p{i} {go_type(t, types, packages, False)}" for i, t in enumerate(e["params"]))
        result = e["result"]
        ret_zero = "" if result == "unit" else go_zero(result, types, packages, False)
        zero_error = "err" if result == "unit" else f"{ret_zero}, err"
        ret_sig = "error" if result == "unit" else f"({go_type(result, types, packages, False)}, error)"
        lines += ["", f"func (b Bindings) {name}({params}) {ret_sig} {{"]
        inputs = []
        for i, tag in enumerate(e["params"]):
            if tag in LEGACY_FALLIBLE:
                lines += [f"    input{i}, err := binding.Encode{LEGACY_RICH[tag]}(p{i})", f"    if err != nil {{ return {zero_error} }}"]
                inputs.append(f"input{i}")
            elif tag == "optional_i64":
                inputs.append(f"binding.EncodeOptional(p{i})")
            elif tag in NARROW_INTS or tag == "u64":
                inputs.append(f"binding.Encode{GO_CODEC_NAME[tag]}(p{i})")
            elif tag == "instant":
                inputs.append(f"binding.EncodeInstant(p{i})")
            elif tag in FLOATS:
                lines += [f'    input{i}, err := binding.Encode{GO_CODEC_NAME[tag]}(p{i}, "$p{i}")', f"    if err != nil {{ return {zero_error} }}"]
                inputs.append(f"input{i}")
            elif is_wire_tag(tag):
                w_expr = go_wire_write(tag, types, "w", f"p{i}", f'"$p{i}"', "0", "imp", packages, False)
                lines += [
                    f"    input{i}, err := binding.EncodeWire(func(w *binding.WireWriter) error {{ return {w_expr} }})",
                    f"    if err != nil {{ return {zero_error} }}",
                ]
                inputs.append(f"input{i}")
            else:
                inputs.append(f"{{Tag: {tags[tag]}, Data: p{i}}}")
        args = ", ".join(inputs)
        lines += [
            f'    value, err := b.call.Invoke({e["id"]}, []binding.Scalar{{{args}}})',
            "    if err != nil {",
            "        return err" if result == "unit" else f"        return {ret_zero}, err",
            "    }",
            f"    if value.Tag != {tags[result]} {{",
            "        return unexpected()" if result == "unit" else f"        return {ret_zero}, unexpected()",
            "    }",
        ]
        if result == "unit":
            lines.append("    return nil")
        elif result in LEGACY_RICH:
            lines.append(f"    return binding.Decode{LEGACY_RICH[result]}(value)")
        elif result in NARROW_INTS or result in FLOATS or result in ("u64", "instant"):
            lines.append(f'    return binding.Decode{GO_CODEC_NAME[result]}(value, "result")')
        elif is_wire_tag(result):
            r_go = go_type(result, types, packages, False)
            r_expr = go_wire_read(result, types, "r", '"result"', "0", "imp", packages, False)
            lines.append(
                f'    return binding.DecodeWire(value, "result", func(r *binding.WireReader) ({r_go}, error) {{ return {r_expr} }})'
            )
        else:
            lines += [
                f"    typed, ok := value.Data.({go_type(result, types, packages, False)})",
                "    if !ok {",
                f"        return {ret_zero}, unexpected()",
                "    }",
                "    return typed, nil",
            ]
        lines.append("}")
    lines += go_service_imports(entries, types, packages)
    imports = "\n".join(lines) + "\n"

    # --- go/exports.go ---
    exp_need_time = any(
        tag_uses_instant(t, types) for e in exports for t in [*e["params"], e["result"]]
    )
    exp_need_unsafe = any(
        tag_uses_optional_record(t, types) for e in exports for t in [*e["params"], e["result"]]
    )
    exp_need_binding = any("public_error" in e for e in exports) or bool(export_type_ids) or any(
        go_uses_binding_pkg(t) for e in exports for t in [*e["params"], e["result"]]
    )

    lines = ["package main", ""]
    if exp_need_time:
        lines.append('import "time"')
    if exp_need_unsafe:
        lines.append('import "unsafe"')
    for p, alias in packages.items():
        lines.append(f'import {alias} "{p}"')
    if exp_need_binding:
        lines.append('import "larabind.local/go-adapter/binding"')
    lines.append("")
    if exp_need_time:
        lines.append("var _ time.Time")
    if exp_need_unsafe:
        lines.append("var _ unsafe.Pointer")
    if exp_need_binding:
        lines.append("var _ = binding.ConversionError")
    lines += go_emit_type_helpers(export_type_ids, types, "exp", packages, for_export=True)
    lines += ["func generatedExport(id uint64, args []scalar, caller scopedCaller) (scalar, bool, error) {", "    switch id {"]
    for e in exports:
        lines.append(f'    case {e["id"]}:')
        inputs = ["caller"] if e.get("contextual") else []
        for i, tag in enumerate(e["params"]):
            if tag in LEGACY_RICH:
                lines += [f"        p{i}, err := binding.Decode{LEGACY_RICH[tag]}(args[{i}])", "        if err != nil { return scalar{}, true, err }"]
                inputs.append(f"p{i}")
            elif tag in NARROW_INTS or tag in FLOATS or tag in ("u64", "instant"):
                lines += [f'        p{i}, err := binding.Decode{GO_CODEC_NAME[tag]}(args[{i}], "$p{i}")', "        if err != nil { return scalar{}, true, err }"]
                inputs.append(f"p{i}")
            elif is_wire_tag(tag):
                p_go = go_type(tag, types, packages, True)
                r_expr = go_wire_read(tag, types, "r", f'"$p{i}"', "0", "exp", packages, True)
                lines += [
                    f'        p{i}, err := binding.DecodeWire(args[{i}], "$p{i}", func(r *binding.WireReader) ({p_go}, error) {{ return {r_expr} }})',
                    "        if err != nil { return scalar{}, true, err }",
                ]
                inputs.append(f"p{i}")
            else:
                inputs.append(f"args[{i}].Data.({go_type(tag, types, packages, True)})")
        call = f'{packages[e["package"]]}.{e["symbol"]}({", ".join(inputs)})'
        result = e["result"]
        if e.get("fallible"):
            failure = "exportFailure{}"
            if "public_error" in e:
                failure = ('&binding.Failure{Status: 7, Language: "go", Code: "' + e["public_error"]
                           + '", Message: "Go export returned an error"}')
            if result == "unit":
                lines.append(f"        if err := {call}; err != nil {{ return scalar{{}}, true, {failure} }}")
            else:
                lines += [f"        output, err := {call}", f"        if err != nil {{ return scalar{{}}, true, {failure} }}"]
                call = "output"
        if result == "unit":
            if not e.get("fallible"):
                lines.append(f"        {call}")
            lines.append("        return scalar{}, true, nil")
        elif result in LEGACY_FALLIBLE:
            lines += [f"        value, err := binding.Encode{LEGACY_RICH[result]}({call})", "        return value, true, err"]
        elif result == "optional_i64":
            lines.append(f"        return binding.EncodeOptional({call}), true, nil")
        elif result in NARROW_INTS or result == "u64":
            lines.append(f"        return binding.Encode{GO_CODEC_NAME[result]}({call}), true, nil")
        elif result == "instant":
            lines.append(f"        return binding.EncodeInstant({call}), true, nil")
        elif result in FLOATS:
            lines += [f'        value, err := binding.Encode{GO_CODEC_NAME[result]}({call}, "result")', "        return value, true, err"]
        elif is_wire_tag(result):
            lines += [
                f"        __res := {call}",
                f'        value, err := binding.EncodeWire(func(w *binding.WireWriter) error {{ return {go_wire_write(result, types, "w", "__res", "\"result\"", "0", "exp", packages, True)} }})',
                "        return value, true, err",
            ]
        else:
            lines.append(f"        return scalar{{Tag: {tags[result]}, Data: {call}}}, true, nil")
    lines += ["    }", "    return scalar{}, false, nil", "}", ""]

    c_lines = [
        '#include "_cgo_export.h"',
        '#include "larabind_go.h"',
        "",
        "const uint8_t *polybind_manifest_v1(void) {",
        f'    return (const uint8_t *)"{manifest}";',
        "}",
        "",
    ]
    for i, e in enumerate(exports):
        c_lines += [
            f"static pb_status export_{i}(void *state, pb_engine *engine, uint64_t scope,",
            "    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error fail) {",
            f'    return pb_generated_dispatch(UINT64_C({e["id"]}), state, engine, scope, (pb_value *)args, count, sink, emit, fail);',
            "}",
        ]
        if e["params"]:
            c_lines.append(f"static const uint32_t tags_{i}[] = {{{', '.join(str(tags[t]) for t in e['params'])}}};")
    c_lines += ["", "pb_status polybind_register_v1(pb_engine *engine, const pb_module_api *api) {"]
    if limit is not None:
        c_lines.append("    if (!pb_configure_workers()) return PB_EXECUTION_FAILED;")
    if exports:
        c_lines.append("    static const pb_export exports[] = {")
        for i, e in enumerate(exports):
            name = e["name"]
            arg_tags = f"tags_{i}" if e["params"] else "NULL"
            c_lines.append(
                f'        {{UINT64_C({e["id"]}), {{(const uint8_t *)"{name}", sizeof("{name}") - 1}}, '
                f'{arg_tags}, {len(e["params"])}, {tags[e["result"]]}, 0, export_{i}}},'
            )
        c_lines += ["    };", "    return pb_go_register(engine, api, exports, sizeof(exports) / sizeof(*exports));"]
    else:
        c_lines.append("    return pb_go_register(engine, api, NULL, 0);")
    c_lines += ["}", ""]
    return imports, "\n".join(lines), "\n".join(c_lines)


def publish(discovery, destination, tags, canonical, limits=None):
    limits = limits or {}
    codes = discovery["manifest"].get("error_codes", {})
    entries = [dict(e, public_error=codes[e["name"]]) if e["name"] in codes else e
               for e in discovery["manifest"]["exports"]]
    contexts = set(discovery.get("contextual", []))
    entries = [dict(e, contextual=True) if e["name"] in contexts else e for e in entries]
    types = discovery["manifest"].get("types", {})
    if len({e["package"] for e in entries if e["language"] == "rust"}) > 1:
        raise ValueError("generation currently expects one Rust crate per aggregate")
    fingerprint = discovery["manifest"]["sha256"]

    def provider_digest(role):
        return hashlib.sha256(f"{fingerprint}:{role}".encode()).hexdigest()

    go_imports, go_code, go_exports = go_bindings(entries, types, tags, provider_digest("go"), limits.get("go"))
    rust_imports, rust_exports = rust(entries, types, tags, provider_digest("rust"), limits.get("rust"))
    sources = {
        "manifest.json": canonical(discovery["manifest"]),
        "diagnostics.json": canonical(discovery["diagnostics"]),
        "php/Bindings.php": php(entries, types, tags, fingerprint).encode(),
        "php/BindingCodec.php": (HERE.parents[1] / "adapters/php/BindingCodec.php").read_bytes(),
        "rust/imports.rs": rust_imports.encode(),
        "rust/exports.rs": rust_exports.encode(),
        "go/imports/imports.go": go_imports.encode(),
        "go/exports.go": go_code.encode(),
        "go/exports.c": go_exports.encode(),
        "go/bridge.go": (HERE / "go_bridge.go.in").read_bytes(),
        "go/bridge.h": (HERE / "go_bridge.h").read_bytes(),
    }
    if "objects" in discovery:
        from objects import render as object_files
        sources.update(object_files(discovery["objects"], set()))
    if "streams" in discovery:
        from streams import render, native
        specs = discovery["streams"]
        sources["php/Streams.php"] = render(specs).encode()
        rust_streams, go_streams = native(specs)
        sources["rust/imports.rs"] += rust_streams.encode()
        sources["go/imports/streams.go"] = go_streams.encode()
    if "go" in limits:
        sources["go/workers.go"] = f"""package main

import "C"
import (
    "sync"
    "larabind.local/go-adapter/parallel"
)

var configureWorkers sync.Once
var workersReady C.int

//export pb_configure_workers
func pb_configure_workers() C.int {{
    configureWorkers.Do(func() {{
        if parallel.SetWorkerLimit({limits["go"]}) == nil {{
            workersReady = 1
        }}
    }})
    return workersReady
}}
""".encode()
    digest = hashlib.sha256(
        canonical({p: hashlib.sha256(c).hexdigest() for p, c in sources.items()})
    ).hexdigest()
    destination.mkdir(parents=True, exist_ok=True)
    published = destination / digest
    with tempfile.TemporaryDirectory(prefix=".generation-", dir=destination) as path:
        stage = Path(path)
        output = stage / digest
        if not published.is_dir():
            for name, content in sources.items():
                file = output / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(content)
            try:
                output.rename(published)
            except OSError:
                if not published.is_dir():
                    raise
        for name, content in sources.items():
            if (published / name).read_bytes() != content:
                raise ValueError(f"existing generation failed integrity check: {name}")
        pointer = stage / "current.json"
        pointer.write_bytes(canonical({"generation": digest, "manifest": discovery["manifest"]["sha256"]}))
        pointer.replace(destination / "current.json")
    return published
