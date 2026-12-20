---
title: Find and use native methods
sidebar_label: Bindings
---

In Laravel, import a generated class directly. For an application with an
image module and a payment package, the shape of a controller call follows this pattern.

```php
use Rust\Services\ImageService;
use Go\Services\PaymentService;

$bytes = ImageService::processImage($bytes);
$verified = PaymentService::verify($transactionId);
```

The two methods are illustrative. After setup, list the services installed
for this application.

```sh
php artisan larabind:services
php artisan larabind:services --json
```

The table shows each static method, its PHP signature and the generated
file and line relative to the bundle directory in `config/larabind.php`.
Use the JSON fields `method`, `signature`, `file` and `line` for editor tools.
Index the bundle's `php/Rust/Services` and `php/Go/Services` directories
in your IDE. The command opens the configured native runtime and checks
the bundle without calling application methods.

## Bundle reference

Start with the installed bundle directory. The PHP integration is the same across releases, but the callable API depends on the application bundle.

| File | What to look for |
| --- | --- |
| `bundle.json` | Trusted index of release files and provider paths |
| `manifest.json` | Qualified names, signatures, type schemas and export IDs |
| `php/Bindings.php` | PHP method names, argument order and return types |
| `native/` | Precompiled libraries for the enabled languages |
| `build.json` | Target, profile and available provider settings |

Open the generated PHP file in your IDE. For an echo bundle you can list the relevant signatures without executing the file.

```bash
grep -i 'function .*echo' "$LARABIND_BUNDLE/php/Bindings.php"
```

Use the exact method names and parameter order. Editing a generated file breaks its integrity check. If a method is absent, request a release that includes it.

## Selecting modules

A bundle can provide Rust alone, Go alone or both. The normal layout groups application modules in one shared library for each enabled language. Keep all the supplied files together, even if you only call one method.

Plain modules expose application functions. Official Laravel Rust and Laravel Go modules can retain their existing public APIs. A bundle may combine plain and official providers. Availability of an upstream function does not guarantee that the bundle exports it.

## Calling back into PHP

PHP can call either native language. Rust and Go can each call PHP and each other, giving six directions inside one process. Native providers use their supplied bindings. A PHP callback must already be declared in the bundle and loadable by the application. Use the release's PHP bootstrap before opening the runtime.

A service callback can resolve a Laravel container instance. Keep authorization and session access on the PHP thread. Never accept a method name, export ID or native path directly from an untrusted request.

## Native clients

Generated Rust clients can import short modules directly. An invocation
still needs the live call context supplied by its native adapter.

```rust
use imports::{go_app, php_math_service};
let value = php_math_service::instance(call, 2)?;
let reversed = go_app::reverse(call, vec![value, -1])?;
```

The Go client keeps the active invocation in its typed service accessors.

```go
value, err := client.PhpMathService().Instance(2)
if err != nil { return err }
reversed, err := client.RustDemo().Reverse([]int64{value, -1})
```

These examples use the integration fixture. A service uses the language
and owning package, module or class. Ambiguous short names require the
fully qualified generated method. Never retain a client beyond its call.

## Finding the implementation

When the release includes source locations, `php artisan larabind:services`
also lists the Rust or Go declaration. For example, `rust/lab.rs:24`
means line 24 relative to the directory containing the release project's
`project.json`. Open that file in the matching revision of the project.
The JSON field `native` is null for releases without this metadata.
