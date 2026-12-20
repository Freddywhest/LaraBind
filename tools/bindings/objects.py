"""Typed PHP views of native-owned ABI 1.2 object operations."""
import re

TYPES = {"i64": "int", "f64": "float", "text": "string", "bytes": "string", "bool": "bool"}


def render(objects, reserved):
    if not isinstance(objects, list) or not objects:
        raise ValueError("expected a nonempty object contract list")
    sources = {}
    seen = set()
    ids = set(reserved)

    def export(number):
        if type(number) is not int or not 0 < number < 2**63 or number in ids:
            raise ValueError("invalid or conflicting object operation ID")
        ids.add(number)
        return number

    def arguments(params, limit):
        if not isinstance(params, list) or len(params) > limit or any(
                not isinstance(tag, str) or tag not in TYPES for tag in params):
            raise ValueError("invalid object parameter list")
        return [f"{TYPES[tag]} $p{i}" for i, tag in enumerate(params)], [
            f"new Value(Value::{tag.upper()}, $p{i})" for i, tag in enumerate(params)]

    for obj in objects:
        if not isinstance(obj, dict) or obj.keys() != {"language", "name", "open", "params", "release", "methods"}:
            raise ValueError("invalid object declaration")
        name = obj["name"]
        if (obj["language"] not in ("rust", "go") or not isinstance(name, str)
                or not re.fullmatch(r"[A-Z][A-Za-z0-9]{0,79}Object", name)):
            raise ValueError("use a Rust or Go class ending in Object")
        lang = obj["language"].title()
        file = f"php/{lang}/Objects/{name}.php"
        if file.lower() in seen:
            raise ValueError("duplicate object name")
        seen.add(file.lower())
        create, release = export(obj["open"]), export(obj["release"])
        params, args = arguments(obj["params"], 16)
        signature = ", ".join([*params, r"\Closure $operation", "?Runtime $runtime = null"])
        capture = ", ".join(["$runtime", "$operation", *[f"$p{i}" for i in range(len(args))]])
        lines = [r"""<?php
declare(strict_types=1);
""", f"namespace {lang}\\Objects;", r"""
use LaraBind\{Runtime, Value};
""", f"final class {name}", r"""{
    private bool $active = true;
    private function __construct(private Runtime $runtime, private int $scope, private Value $token) {}
    private function __clone() {}
    public function __serialize(): array { throw new \LogicException('Cannot serialize a native object.'); }
    public function __unserialize(array $data): void { throw new \LogicException('Cannot restore a native object.'); }
    public function __debugInfo(): array { return ['active' => $this->active]; }

    /** @param \Closure(self): mixed $operation */""",
                 f"    public static function with({signature}): mixed", "    {",
                 r"        $runtime ??= \app(Runtime::class);",
                 f"        return $runtime->scope(static function (int $scope) use ({capture}) {{",
                 f"            $token = $runtime->invoke($scope, {create}, [{', '.join(args)}]);",
                 r"""            if ($token->tag !== Value::HANDLE) throw new \UnexpectedValueException('Expected native handle.');
            $object = new self($runtime, $scope, $token);
            try {
                return $operation($object);
            } finally {
                $object->active = false;
                unset($object->runtime, $object->token, $object->scope);""",
                 f"                $runtime->invoke($scope, {release}, [$token]);",
                 "            }", "        });", "    }"]
        methods = obj["methods"]
        if not isinstance(methods, dict) or not methods:
            raise ValueError("missing native methods")
        names = {"with"}
        for method, spec in sorted(methods.items()):
            if (not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,79}", method) or method.lower() in names
                    or not isinstance(spec, dict) or spec.keys() != {"id", "params", "result"}
                    or not isinstance(spec["result"], str) or spec["result"] not in (*TYPES, "unit")):
                raise ValueError("invalid or conflicting native method")
            names.add(method.lower())
            operation = export(spec["id"])
            params, args = arguments(spec["params"], 15)
            tag = spec["result"]
            value = "NIL" if tag == "unit" else tag.upper()
            lines.extend(["", f"    public function {method}({', '.join(params)}): {TYPES.get(tag, 'void')}", "    {",
                          r"        if (!$this->active) throw new \LogicException('Expired native object.');",
                          f"        $result = $this->runtime->invoke($this->scope, {operation}, [{', '.join(['$this->token', *args])}]);",
                          f"        if ($result->tag !== Value::{value}) throw new \\UnexpectedValueException('Wrong method result.');"])
            if tag != "unit":
                lines.append("        return $result->data;")
            lines.append("    }")
        sources[file] = "\n".join(lines + ["}", ""]).encode()
    return sources
