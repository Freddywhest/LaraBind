"""Render PHP service imports from verified native export metadata."""
import re
from generate import php_syntax_type


def camel(name):
    parts = re.findall(r"[a-zA-Z0-9]+", name)
    return "".join(part[:1].upper() + part[1:] for part in parts)


def service_files(manifest, locations=None):
    types = manifest.get("types", {})
    groups = {}
    names = set()
    for entry in manifest["exports"]:
        language = entry["language"]
        if language not in ("rust", "go"):
            continue
        path = re.split(r"::|\.", entry["symbol"])
        owner = path[-2] if len(path) > 1 else entry["package"].split("/")[-1]
        service = camel(owner)
        if not service or service[0].isdigit():
            service = "Module" + service
        if not service.endswith("Service"):
            service += "Service"
        method = camel(path[-1])
        if not method or method[0].isdigit():
            method = "call" + method
        method = method[0].lower() + method[1:]
        key = (language.title(), service)
        identity = (language, service.lower(), method.lower())
        if identity in names or any(k != key and k[0] == key[0] and k[1].lower() == service.lower() for k in groups):
            raise ValueError(f"Ambiguous service import {service}::{method}. Rename or exclude an export.")
        names.add(identity)
        groups.setdefault(key, []).append((method, entry))

    def hint(tag):
        name = php_syntax_type(tag, types)
        if tag.removeprefix("optional<").startswith(("record:", "enum:")) and not name.lstrip("?").startswith("\\"):
            return ("?" if name.startswith("?") else "") + "\\LaraBind\\Generated\\" + name.lstrip("?")
        return name

    for (language, service), entries in groups.items():
        lines = ["<?php", "declare(strict_types=1);", "", f"namespace {language}\\Services;", "",
                 "use LaraBind\\Laravel\\Native as NativeScope;", "", f"final class {service}", "{"]
        for method, entry in entries:
            params = ", ".join(f"{hint(tag)} $p{i}" for i, tag in enumerate(entry["params"]))
            args = ", ".join(f"$p{i}" for i in range(len(entry["params"])))
            result = hint(entry["result"])
            prefix = "" if result == "void" else "return "
            if locations and entry["name"] in locations:
                source, line = locations[entry["name"]]
                if not re.fullmatch(r"[A-Za-z0-9 _./+-]+", source) or type(line) is not int or line < 1:
                    raise ValueError("invalid native source location")
                lines.append(f"    #[\\LaraBind\\Attributes\\Source('{source}', {line})]")
            lines += [f"    public static function {method}({params}): {result}", "    {",
                      f"        {prefix}\\app(NativeScope::class)->scope(static fn ($api) => $api->{entry['alias']}({args}));",
                      "    }"]
        yield f"php/{language}/Services/{service}.php", "\n".join(lines + ["}", ""])
