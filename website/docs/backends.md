---
title: Configure PHP
sidebar_label: PHP backends
---

Prefer the packaged extension. Select one backend per runtime. Enablement is specific to the PHP process, so a successful CLI check does not establish that FPM can load the same libraries.

## Extension

Artisan writes the extension directive for Laravel. For a standalone PHP installation, add the absolute path from the installed SDK to the PHP configuration used by your workers.

```ini
extension=/srv/larabind/sdk-1/lib/larabind.so
```

Restart the workers. Verify `extension_loaded('larabind')` from inside the intended application environment. Do not load a second copy with the CLI -d flag when php.ini already enables it.

## Restricted FFI

Use a dedicated trusted FPM master. Ask the administrator to provision a read-only header with the scope `LARABIND_HOST_V1`, the absolute path of the verified host library and the matching host.ffi.h declarations. Keep the SDK and preload code outside web-writable directories.

```ini
opcache.enable=1
opcache.preload=/srv/larabind/sdk-1/php-ffi/PreloadedHost.php
ffi.enable=preload
ffi.preload=/srv/larabind/host.preload.h
```

Use `\LaraBind\FfiBackend::preloaded()` in the Laravel backend factory or in Bundle::open inside the worker. Preload only the host and definitions. Application modules load after fork. Restart the master when changing these files. The factory rejects dynamic declarations in preloaded mode.

## Dynamic FFI

If your deployment explicitly permits dynamic FFI, use the matching library and header from one verified SDK.

```php
$lib = '/srv/larabind/sdk-1/lib';
$host = PHP_OS_FAMILY === 'Darwin' ? 'host.dylib' : 'host.so';
$backend = \LaraBind\FfiBackend::open(
    "$lib/$host",
    file_get_contents("$lib/host.ffi.h")
);
```

Both FFI modes allow trusted native code to execute. Do not relax policy for an untrusted application. FFI has no general guarantee of recovery from a fatal PHP bailout.
