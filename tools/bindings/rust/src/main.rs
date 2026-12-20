use serde_json::{Value, json};
use std::{collections::BTreeMap, env, fs, process::ExitCode};
use syn::{
    Attribute, Fields, FnArg, GenericArgument, Item, Meta, PathArguments, ReturnType, Type,
    UseTree, Visibility,
};

fn canonical_optional(inner: String) -> String {
    match inner.as_str() {
        "i64" => "optional_i64".into(),
        "text" => "optional_text".into(),
        _ => format!("optional<{inner}>"),
    }
}

fn canonical_list(inner: String) -> String {
    match inner.as_str() {
        "i64" => "list_i64".into(),
        "text" => "list_text".into(),
        _ => format!("list<{inner}>"),
    }
}

fn canonical_map(key: &str, val: String) -> String {
    if key == "text" && val == "text" {
        "map_text".into()
    } else {
        format!("map<{key},{val}>")
    }
}

fn resolve_user_path(
    segments: &[String],
    module_prefix: &str,
    imports: &BTreeMap<String, String>,
) -> String {
    if segments.first().is_some_and(|s| s == "crate") {
        return segments[1..].join("::");
    }
    if segments.first().is_some_and(|s| s == "self") {
        let rest = segments[1..].join("::");
        return if module_prefix.is_empty() {
            rest
        } else {
            format!("{module_prefix}{rest}")
        };
    }
    if segments.first().is_some_and(|s| s == "super") {
        let mut mods: Vec<&str> = module_prefix
            .trim_end_matches("::")
            .split("::")
            .filter(|s| !s.is_empty())
            .collect();
        let mut idx = 0;
        while idx < segments.len() && segments[idx] == "super" {
            mods.pop();
            idx += 1;
        }
        let rest = segments[idx..].join("::");
        return if mods.is_empty() {
            rest
        } else {
            format!("{}::{rest}", mods.join("::"))
        };
    }
    if let Some(first) = segments.first()
        && let Some(target) = imports.get(first)
    {
        if segments.len() == 1 {
            return target.clone();
        }
        return format!("{target}::{}", segments[1..].join("::"));
    }
    let joined = segments.join("::");
    if segments.len() == 1 && !module_prefix.is_empty() {
        format!("{module_prefix}{joined}")
    } else {
        joined
    }
}

fn parse_type(
    ty: &Type,
    module_prefix: &str,
    imports: &BTreeMap<String, String>,
    depth: usize,
) -> Option<String> {
    if depth > 16 {
        return None;
    }
    if let Type::Tuple(tuple) = ty
        && tuple.elems.is_empty()
    {
        return Some("unit".into());
    }
    let Type::Path(path) = ty else { return None };
    if path.qself.is_some() || path.path.leading_colon.is_some() {
        return None;
    }
    let last = path.path.segments.last()?;
    let seg_names: Vec<String> = path
        .path
        .segments
        .iter()
        .map(|s| s.ident.to_string())
        .collect();
    let all_prefix_plain = path.path.segments.iter().take(seg_names.len() - 1).all(|s| {
        matches!(s.arguments, PathArguments::None)
    });
    if !all_prefix_plain {
        return None;
    }

    // Check Timestamp from larabind_rust_adapter / pb
    if matches!(last.arguments, PathArguments::None) && last.ident == "Timestamp" {
        let valid_ts = seg_names.len() == 1
            || matches!(
                seg_names.iter().map(String::as_str).collect::<Vec<_>>().as_slice(),
                ["pb", "Timestamp"]
                    | ["pb", "binding", "Timestamp"]
                    | ["binding", "Timestamp"]
                    | ["larabind_rust_adapter", "Timestamp"]
                    | ["larabind_rust_adapter", "binding", "Timestamp"]
            );
        if valid_ts {
            return Some("instant".into());
        }
    }

    if seg_names.len() == 1 && matches!(last.arguments, PathArguments::None) {
        match last.ident.to_string().as_str() {
            "bool" => return Some("bool".into()),
            "i8" => return Some("i8".into()),
            "i16" => return Some("i16".into()),
            "i32" => return Some("i32".into()),
            "i64" => return Some("i64".into()),
            "u8" => return Some("u8".into()),
            "u16" => return Some("u16".into()),
            "u32" => return Some("u32".into()),
            "u64" => return Some("u64".into()),
            "f32" => return Some("f32".into()),
            "f64" => return Some("f64".into()),
            "String" => return Some("text".into()),
            _ => {}
        }
    }

    // Std containers: Option<T>, Vec<T>, BTreeMap<K, V>
    let is_std_vec = last.ident == "Vec"
        && (seg_names.len() == 1 || seg_names == ["std", "vec", "Vec"]);
    let is_std_opt = last.ident == "Option"
        && (seg_names.len() == 1 || seg_names == ["std", "option", "Option"]);
    let is_std_map = last.ident == "BTreeMap"
        && (seg_names.len() == 1 || seg_names == ["std", "collections", "BTreeMap"]);

    if (is_std_vec || is_std_opt)
        && let PathArguments::AngleBracketed(args) = &last.arguments
        && args.args.len() == 1
        && let Some(GenericArgument::Type(inner_ty)) = args.args.first()
    {
        if is_std_vec
            && let Type::Path(ep) = inner_ty
            && ep.qself.is_none()
            && ep.path.is_ident("u8")
        {
            return Some("bytes".into());
        }
        let inner = parse_type(inner_ty, module_prefix, imports, depth + 1)?;
        if inner == "unit" {
            return None;
        }
        return Some(if is_std_vec {
            canonical_list(inner)
        } else {
            canonical_optional(inner)
        });
    }

    if is_std_map
        && let PathArguments::AngleBracketed(args) = &last.arguments
        && args.args.len() == 2
    {
        let mut iter = args.args.iter();
        let Some(GenericArgument::Type(k_ty)) = iter.next() else { return None };
        let Some(GenericArgument::Type(v_ty)) = iter.next() else { return None };
        let key = parse_type(k_ty, module_prefix, imports, depth + 1)?;
        if key != "text" && key != "i64" {
            return None;
        }
        let val = parse_type(v_ty, module_prefix, imports, depth + 1)?;
        if val == "unit" {
            return None;
        }
        return Some(canonical_map(&key, val));
    }

    // Named user struct or enum reference
    if matches!(last.arguments, PathArguments::None) {
        let target = resolve_user_path(&seg_names, module_prefix, imports);
        if !target.is_empty() {
            return Some(format!("ref:rust:{target}"));
        }
    }
    None
}

// Only erase Box for a direct optional link back to this record. The Rust
// generator reconstructs exactly that owning edge when decoding the value.
fn recursive_link(
    ty: &Type,
    owner: &str,
    prefix: &str,
    imports: &BTreeMap<String, String>,
) -> Option<String> {
    fn argument<'a>(ty: &'a Type, expected: &str, module: &str) -> Option<&'a Type> {
        let Type::Path(t) = ty else { return None };
        let segments = &t.path.segments;
        let last = segments.last()?;
        if t.qself.is_some() || last.ident != expected
            || !(segments.len() == 1 || (segments.len() == 3
                && segments[0].ident == "std" && segments[1].ident == module)) {
            return None;
        }
        let PathArguments::AngleBracketed(args) = &last.arguments else { return None };
        let GenericArgument::Type(inner) = args.args.first()? else { return None };
        (args.args.len() == 1).then_some(inner)
    }
    let boxed = argument(ty, "Option", "option")?;
    let target = argument(boxed, "Box", "boxed")?;
    let tag = parse_type(target, prefix, imports, 2)?;
    (tag == format!("ref:rust:{owner}")).then(|| canonical_optional(tag))
}

fn output_type(
    output: &ReturnType,
    module_prefix: &str,
    imports: &BTreeMap<String, String>,
) -> Option<(String, bool)> {
    let ReturnType::Type(_, ty) = output else {
        return Some(("unit".into(), false));
    };
    if let Some(tag) = parse_type(ty, module_prefix, imports, 0)
        && !tag.starts_with("ref:rust:Result")
    {
        // Note: `Result` without generic arguments would look like a ref, handled below
        return Some((tag, false));
    }
    let Type::Path(path) = ty.as_ref() else { return None };
    if path.qself.is_some() || path.path.leading_colon.is_some() {
        return None;
    }
    let last = path.path.segments.last()?;
    let seg_names: Vec<String> = path.path.segments.iter().map(|s| s.ident.to_string()).collect();
    let is_std_result = last.ident == "Result"
        && (seg_names.len() == 1 || seg_names == ["std", "result", "Result"]);
    if !is_std_result {
        return None;
    }
    let PathArguments::AngleBracketed(args) = &last.arguments else { return None };
    if args.args.len() != 2 {
        return None;
    }
    let GenericArgument::Type(value) = args.args.first()? else { return None };
    Some((parse_type(value, module_prefix, imports, 0)?, true))
}

enum AttrStatus {
    Normal,
    Ignored,
    MalformedIgnore,
    Conditional,
}

fn classify_attrs(attrs: &[Attribute]) -> AttrStatus {
    let mut ignored = false;
    for attr in attrs {
        let segs: Vec<String> = attr.path().segments.iter().map(|s| s.ident.to_string()).collect();
        if segs.first().is_some_and(|s| s == "larabind" || s == "polybind") {
            if segs.len() == 2 && segs[1] == "ignore" {
                if matches!(attr.meta, Meta::Path(_)) {
                    ignored = true;
                } else {
                    return AttrStatus::MalformedIgnore;
                }
            } else {
                return AttrStatus::MalformedIgnore;
            }
            continue;
        }
        if segs.len() == 1 && segs[0] == "ignore" {
            // Standard #[ignore] is only valid on #[test] fns, treat non-doc unknown attributes below
        }
        let allowed = segs.len() == 1
            && matches!(
                segs[0].as_str(),
                "doc"
                    | "inline"
                    | "must_use"
                    | "deprecated"
                    | "allow"
                    | "warn"
                    | "deny"
                    | "forbid"
                    | "derive"
                    | "repr"
                    | "cold"
                    | "track_caller"
            );
        if !allowed {
            return AttrStatus::Conditional;
        }
    }
    if ignored {
        AttrStatus::Ignored
    } else {
        AttrStatus::Normal
    }
}

fn collect_use_tree(tree: &UseTree, prefix: &str, module_prefix: &str, imports: &mut BTreeMap<String, String>) {
    match tree {
        UseTree::Path(p) => {
            let next = if prefix.is_empty() {
                p.ident.to_string()
            } else {
                format!("{prefix}::{}", p.ident)
            };
            collect_use_tree(&p.tree, &next, module_prefix, imports);
        }
        UseTree::Name(n) => {
            let ident = n.ident.to_string();
            if ident == "self" {
                if let Some(last) = prefix.rsplit("::").next() {
                    let segs: Vec<String> = prefix.split("::").map(str::to_owned).collect();
                    let resolved = resolve_user_path(&segs, module_prefix, &BTreeMap::new());
                    imports.insert(last.to_owned(), resolved);
                }
                return;
            }
            let full = if prefix.is_empty() {
                ident.clone()
            } else {
                format!("{prefix}::{ident}")
            };
            let segs: Vec<String> = full.split("::").map(str::to_owned).collect();
            // Do not overwrite std container names with crate paths
            if !matches!(segs.first().map(String::as_str), Some("std" | "core" | "alloc" | "larabind_rust_adapter")) {
                let resolved = resolve_user_path(&segs, module_prefix, &BTreeMap::new());
                imports.insert(ident, resolved);
            }
        }
        UseTree::Rename(r) => {
            let full = if prefix.is_empty() {
                r.ident.to_string()
            } else {
                format!("{prefix}::{}", r.ident)
            };
            let segs: Vec<String> = full.split("::").map(str::to_owned).collect();
            if !matches!(segs.first().map(String::as_str), Some("std" | "core" | "alloc")) {
                let resolved = resolve_user_path(&segs, module_prefix, &BTreeMap::new());
                imports.insert(r.rename.to_string(), resolved);
            }
        }
        UseTree::Group(g) => {
            for item in &g.items {
                collect_use_tree(item, prefix, module_prefix, imports);
            }
        }
        UseTree::Glob(_) => {}
    }
}

struct WalkOut {
    declarations: Vec<Value>,
    types: Vec<Value>,
    excluded_types: Vec<String>,
}

fn collect_callable(
    sig: &syn::Signature,
    attrs: &[Attribute],
    prefix: &str,
    imports: &BTreeMap<String, String>,
    owner: Option<&str>,
    source: &std::path::Path,
    out: &mut WalkOut,
) {
    let name = match owner {
        Some(owner) => format!("{owner}::{}", sig.ident),
        None => format!("{prefix}{}", sig.ident),
    };
    let unsupported = match classify_attrs(attrs) {
        AttrStatus::Ignored => return,
        AttrStatus::MalformedIgnore => Some("malformed Rust ignore attribute"),
        AttrStatus::Conditional => Some("conditional or macro-controlled Rust item"),
        AttrStatus::Normal => None,
    };
    if let Some(reason) = unsupported {
        out.declarations.push(json!({"name": name, "reason": reason}));
        return;
    }
    // A leading adapter borrow is injected by dispatch and never crosses the ABI.
    let contextual = owner.is_none() && matches!(sig.inputs.first(),
        Some(FnArg::Typed(arg)) if matches!(arg.ty.as_ref(),
            Type::Reference(r) if r.mutability.is_none() && matches!(r.elem.as_ref(),
                Type::Path(p) if p.qself.is_none() && p.path.segments.len() == 2
                    && p.path.segments[0].ident == "larabind_rust_adapter"
                    && p.path.segments[1].ident == "Call")));

    let mut receiver = None;
    let params: Option<Vec<_>> = sig.inputs.iter().skip(usize::from(contextual)).map(|arg| match arg {
        FnArg::Typed(arg) => parse_type(&arg.ty, prefix, imports, 0).filter(|tag| tag != "unit"),
        FnArg::Receiver(arg) if arg.colon_token.is_none()
            && !(arg.reference.is_some() && arg.mutability.is_some()) => {
            receiver = Some(if arg.reference.is_some() { "borrow" } else { "value" });
            Some(format!("ref:rust:{}", owner?))
        }
        _ => None,
    }).collect();
    if let (Some(params), Some((result, fallible))) = (params, output_type(&sig.output, prefix, imports))
        && sig.generics.params.is_empty()
        && sig.generics.where_clause.is_none()
        && sig.asyncness.is_none()
        && sig.unsafety.is_none()
        && sig.abi.is_none()
        && sig.variadic.is_none()
        && !sig.ident.to_string().starts_with("r#")
    {
        let mut entry = json!({"name": name, "params": params, "result": result, "fallible": fallible});
        entry["source"] = json!(source);
        entry["line"] = json!(sig.ident.span().start().line);
        if contextual { entry["contextual"] = json!(true); }
        if let Some(mode) = receiver {
            entry["receiver"] = json!(mode);
        }
        out.declarations.push(entry);
    } else {
        out.declarations.push(json!({"name": name, "reason": "unsupported Rust function signature or mutable receiver"}));
    }
}

// Follow only rustc's ordinary file layouts beneath the configured crate root.
// Custom paths, cfg and macro expansion require compiler-specific discovery.
fn module_file(dir: &std::path::Path, ident: &str) -> Result<(syn::File, std::path::PathBuf), Box<dyn std::error::Error>> {
    let flat = dir.join(format!("{ident}.rs"));
    let nested = dir.join(ident).join("mod.rs");
    let path = match (flat.try_exists()?, nested.try_exists()?) {
        (true, false) => flat,
        (false, true) => nested,
        (true, true) => return Err(format!("ambiguous Rust module {ident}").into()),
        _ => return Err(format!("missing Rust module {ident}").into()),
    };
    if path.is_symlink() || !path.is_file() {
        return Err(format!("expected regular Rust source for {ident}").into());
    }
    let file = syn::parse_file(&fs::read_to_string(&path)?)
        .map_err(|error| format!("{}: {error}", path.display()))?;
    Ok((file, path))
}

fn walk(
    items: &[Item],
    prefix: &str,
    dir: &std::path::Path,
    source: &std::path::Path,
    out: &mut WalkOut,
) -> Result<(), Box<dyn std::error::Error>> {
    if prefix.matches("::").count() > 64 {
        return Err("Rust module depth exceeds 64".into());
    }
    let mut imports = BTreeMap::new();
    for item in items {
        if let Item::Use(u) = item {
            collect_use_tree(&u.tree, "", prefix, &mut imports);
        }
    }

    for item in items {
        match item {
            Item::Mod(module) => {
                if !matches!(module.vis, Visibility::Public(_)) {
                    continue;
                }
                let name = format!("{prefix}{}", module.ident);
                match classify_attrs(&module.attrs) {
                    AttrStatus::Ignored => continue,
                    AttrStatus::MalformedIgnore => {
                        out.declarations.push(json!({"name": name, "reason": "malformed Rust ignore attribute"}));
                        continue;
                    }
                    AttrStatus::Conditional => {
                        out.declarations.push(json!({"name": name, "reason": "conditional or macro-controlled Rust item"}));
                        continue;
                    }
                    AttrStatus::Normal => {}
                }
                let ident = module.ident.to_string();
                if ident.starts_with("r#") {
                    out.declarations.push(json!({"name": name, "reason": "unsupported raw module identifier"}));
                    continue;
                }
                let child = dir.join(&ident);
                if child.is_symlink() {
                    return Err(format!("refusing symlinked Rust module directory {name}").into());
                }
                if let Some((_, inner)) = &module.content {
                    walk(inner, &format!("{name}::"), &child, source, out)?;
                } else {
                    let (file, path) = module_file(dir, &ident)?;
                    if !matches!(classify_attrs(&file.attrs), AttrStatus::Normal) {
                        out.declarations.push(json!({"name": name, "reason": "unsupported Rust module file attributes"}));
                        continue;
                    }
                    walk(&file.items, &format!("{name}::"), &child, &path, out)?;
                }
            }
            Item::Fn(function) if matches!(function.vis, Visibility::Public(_)) => {
                collect_callable(&function.sig, &function.attrs, prefix, &imports, None, source, out);
            }
            Item::Impl(block) if block.trait_.is_none() => {
                let Some(tag) = parse_type(&block.self_ty, prefix, &imports, 0) else { continue };
                let Some(owner) = tag.strip_prefix("ref:rust:") else { continue };
                let policy = classify_attrs(&block.attrs);
                if matches!(policy, AttrStatus::Ignored) { continue; }
                let mut local = imports.clone();
                local.insert("Self".into(), owner.to_owned());
                for item in &block.items {
                    let syn::ImplItem::Fn(method) = item else { continue };
                    if !matches!(method.vis, Visibility::Public(_)) || method.sig.receiver().is_none()
                        || matches!(classify_attrs(&method.attrs), AttrStatus::Ignored) {
                        continue;
                    }
                    if !matches!(policy, AttrStatus::Normal) || !block.generics.params.is_empty()
                        || block.generics.where_clause.is_some() {
                        out.declarations.push(json!({
                            "name": format!("{owner}::{}", method.sig.ident),
                            "reason": "conditional, generic or unsupported Rust implementation",
                        }));
                        continue;
                    }
                    collect_callable(&method.sig, &method.attrs, prefix, &local, Some(owner), source, out);
                }
            }
            Item::Struct(st) => {
                if !matches!(st.vis, Visibility::Public(_)) {
                    continue;
                }
                let name = format!("{prefix}{}", st.ident);
                match classify_attrs(&st.attrs) {
                    AttrStatus::Ignored => {
                        out.excluded_types.push(name);
                        continue;
                    }
                    AttrStatus::MalformedIgnore => {
                        out.excluded_types.push(name.clone());
                        out.declarations.push(json!({"name": name, "reason": "malformed Rust ignore attribute"}));
                        continue;
                    }
                    AttrStatus::Conditional => continue,
                    AttrStatus::Normal => {}
                }
                if !st.generics.params.is_empty() || st.generics.where_clause.is_some() || st.ident.to_string().starts_with("r#") {
                    continue;
                }
                let Fields::Named(named) = &st.fields else { continue };
                if named.named.is_empty() {
                    continue;
                }
                let mut fields = Vec::new();
                let mut eligible = true;
                let mut field_imports = imports.clone();
                field_imports.insert("Self".into(), name.clone());
                for field in &named.named {
                    if !matches!(field.vis, Visibility::Public(_))
                        || !matches!(classify_attrs(&field.attrs), AttrStatus::Normal)
                    {
                        eligible = false;
                        break;
                    }
                    let Some(ident) = &field.ident else {
                        eligible = false;
                        break;
                    };
                    let fname = ident.to_string();
                    if fname.starts_with("r#") {
                        eligible = false;
                        break;
                    }
                    let Some(fty) = parse_type(&field.ty, prefix, &field_imports, 0)
                        .or_else(|| recursive_link(&field.ty, &name, prefix, &field_imports))
                        .filter(|t| t != "unit") else {
                        eligible = false;
                        break;
                    };
                    fields.push(json!({"name": fname, "type": fty}));
                }
                if eligible {
                    out.types.push(json!({
                        "kind": "record",
                        "name": name,
                        "fields": fields,
                    }));
                }
            }
            Item::Enum(en) => {
                if !matches!(en.vis, Visibility::Public(_)) {
                    continue;
                }
                let name = format!("{prefix}{}", en.ident);
                match classify_attrs(&en.attrs) {
                    AttrStatus::Ignored => {
                        out.excluded_types.push(name);
                        continue;
                    }
                    AttrStatus::MalformedIgnore => {
                        out.excluded_types.push(name.clone());
                        out.declarations.push(json!({"name": name, "reason": "malformed Rust ignore attribute"}));
                        continue;
                    }
                    AttrStatus::Conditional => continue,
                    AttrStatus::Normal => {}
                }
                if !en.generics.params.is_empty()
                    || en.generics.where_clause.is_some()
                    || en.variants.is_empty()
                    || en.ident.to_string().starts_with("r#")
                {
                    continue;
                }
                let mut variants = Vec::new();
                let mut eligible = true;
                for v in &en.variants {
                    if !matches!(v.fields, Fields::Unit)
                        || !matches!(classify_attrs(&v.attrs), AttrStatus::Normal)
                        || v.ident.to_string().starts_with("r#")
                    {
                        eligible = false;
                        break;
                    }
                    variants.push(json!({"name": v.ident.to_string()}));
                }
                if eligible {
                    out.types.push(json!({
                        "kind": "enum",
                        "name": name,
                        "backing": "unit",
                        "variants": variants,
                    }));
                }
            }
            _ => {}
        }
    }
    Ok(())
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let path = env::args_os().nth(1).ok_or("usage: larabind-rust-discover CRATE_ROOT")?;
    let path = fs::canonicalize(path)?;
    let file = syn::parse_file(&fs::read_to_string(&path)?)?;
    if file.attrs.iter().any(|attr| {
        !attr.path().is_ident("doc")
            && !attr.path().is_ident("allow")
            && !attr.path().is_ident("warn")
            && !attr.path().is_ident("deny")
            && !attr.path().is_ident("forbid")
    }) {
        return Err("crate-level attributes require compiler-aware discovery".into());
    }
    let mut out = WalkOut {
        declarations: Vec::new(),
        types: Vec::new(),
        excluded_types: Vec::new(),
    };
    walk(&file.items, "", path.parent().ok_or("missing source directory")?, &path, &mut out)?;
    println!(
        "{}",
        serde_json::to_string(&json!({
            "declarations": out.declarations,
            "types": out.types,
            "excluded_types": out.excluded_types,
        }))?
    );
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("Rust discovery: {error}");
            ExitCode::FAILURE
        }
    }
}
