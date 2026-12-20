---
title: Make your first call
sidebar_label: Plain PHP
---

This example uses the plain **echo** release bundle with both providers enabled. Check `php/Bindings.php` inside your installed bundle for `rust_app_echo` and `go_larabind_local_application_app_Echo`. Other bundles have different methods.

Save this as `hello.php` beside your project's vendor directory.

```php
<?php
declare(strict_types=1);

use LaraBind\Bundle;
use LaraBind\ExtensionBackend;
use LaraBind\Generated\Bindings;

require __DIR__.'/vendor/autoload.php';

$path = getenv('LARABIND_BUNDLE');
$pin = getenv('LARABIND_BUNDLE_SHA256');
if (!$path || !$pin) {
    throw new RuntimeException('Configure the bundle path and digest.');
}

$runtime = Bundle::open(new ExtensionBackend(), $path, $pin);
try {
    echo $runtime->scope(static function (int $scope) use ($runtime): string {
        $api = new Bindings($runtime, $scope);
        $message = $api->rust_app_echo('Hello LaraBind');
        return $api->go_larabind_local_application_app_Echo($message);
    }), PHP_EOL;
} finally {
    $runtime->close();
}
```

Run it in the shell used for [installation](installation.md).

```bash
php -d extension="$SDK/lib/larabind.so" hello.php
```

Expected output is `Hello LaraBind`. PHP calls Rust first, then passes the result to Go. Both calls run inside this PHP process.

## Why use a scope?

A scope identifies the current call context. Temporary handles and callbacks belong to it. Return ordinary values before the closure ends. Never cache a Bindings instance, token or suspended reader for a future request.

Use one pinned generation per process. When the release changes, start a fresh worker. Calling close releases the host's resources but does not unload native code safely for replacement.
