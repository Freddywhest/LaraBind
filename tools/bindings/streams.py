"""Compile explicit ADR 011 ABI contracts into scoped PHP reader methods."""
import json
import re

TYPES = {"i64": "int", "bool": "bool", "bytes": "string", "text": "string", "f64": "float"}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate stream declaration field")
    return obj


def compile_streams(path):
    specs = json.loads(path.read_text(), object_pairs_hook=unique)
    return render(specs)


def render(specs):
    if not isinstance(specs, list) or not specs:
        raise ValueError("expected a nonempty stream declaration list")
    seen = set()
    signatures = {}
    lines = [r"""<?php
declare(strict_types=1);

namespace LaraBind\Generated;

use LaraBind\{NativeStream, Runtime, Value};

final readonly class Streams
{
    public function __construct(private Runtime $runtime, private int $scope) {}
"""]
    for spec in specs:
        if not isinstance(spec, dict) or set(spec) != {"name", "open", "pull", "close", "params"}:
            raise ValueError("expected name, open, pull, close and params")
        name = spec["name"]
        if (not isinstance(name, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,95}", name)
                or name.lower() in seen):
            raise ValueError("invalid or duplicate stream method")
        seen.add(name.lower())
        params = spec["params"]
        if (not isinstance(params, list) or len(params) > 16
                or any(not isinstance(tag, str) or tag not in TYPES for tag in params)):
            raise ValueError("expected up to 16 scalar stream parameters")
        for role in ("open", "pull", "close"):
            number = spec[role]
            if type(number) is not int or not 0 < number < 2**63:
                raise ValueError("expected a positive signed 64-bit export ID")
            signature = (role, tuple(params) if role == "open" else ())
            if signatures.setdefault(number, signature) != signature:
                raise ValueError("conflicting stream export signatures")
        args = [f"{TYPES[tag]} $p{i}" for i, tag in enumerate(params)]
        args.extend(["int $limit", "int $maxItems", "?int $deadlineNs = null", r"?\Closure $cancelled = null"])
        values = ", ".join(f"new Value(Value::{tag.upper()}, $p{i})" for i, tag in enumerate(params))
        ids = ", ".join(str(spec[k]) for k in ("open", "pull", "close"))
        lines.extend([r"    /** @return \Generator<int,string> */",
                      f"    public function {name}({', '.join(args)}): " + r"\Generator",
                      "    {", f"        $stream = new NativeStream($this->runtime, {ids});",
                      f"        return $stream->items($this->scope, [{values}], $limit, $maxItems, $deadlineNs, $cancelled);",
                      "    }", ""])
    return "\n".join(lines + ["}", ""])


def native(specs):
    """Generate consumers alongside ordinary imports. Each stream has explicit ABI roles."""
    rust_types = {"text": "String", "bool": "bool", "i64": "i64", "bytes": "Vec<u8>", "f64": "f64"}
    go_types = {"text": "string", "bool": "bool", "i64": "int64", "bytes": "[]byte", "f64": "float64"}
    tags = {"text": 4, "bool": 1, "i64": 2, "bytes": 5, "f64": 3}
    rust = [""]
    go = ['package bindings', 'import "context"', 'import "larabind.local/go-adapter/stream"',
          'import "larabind.local/go-adapter/binding"']
    for spec in specs:
        name = spec["name"]
        ids = ", ".join(str(spec[k]) for k in ("open", "pull", "close"))
        args = list(enumerate(spec["params"]))
        rp = "".join(f"p{i}: {rust_types[tag]}, " for i, tag in args)
        rv = ", ".join(f"Scalar::{tag.title()}(p{i})" for i, tag in args)
        rust.extend(["#[allow(non_snake_case)]",
            f"pub fn stream_{name}(call: &pb::Call<'_>, {rp}budget: pb::stream::Budget,",
            "    visit: impl FnMut(&[u8]) -> Result<(), BindingError>) -> Result<(), BindingError> {",
            f"    pb::stream::consume(call, [{ids}], &[{rv}], budget, visit)", "}"])
        gp = "".join(f"p{i} {go_types[tag]}, " for i, tag in args)
        gv = ", ".join(f"{{Tag: {tags[tag]}, Data: p{i}}}" for i, tag in args)
        go.extend([f"func (b Bindings) Stream{name[0].upper()+name[1:]}(ctx context.Context, {gp}bytes, items uint64, visit func([]byte) error) error {{",
            f"    return stream.Consume(ctx, b.call, [3]uint64{{{ids}}}, []binding.Scalar{{{gv}}}, bytes, items, visit)", "}"])
    return "\n".join(rust) + "\n", "\n".join(go) + "\n"
