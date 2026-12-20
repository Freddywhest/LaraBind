---
title: Integrate with Laravel
sidebar_label: Laravel
---

After installing the **roddy/larabind** distribution,
run the [Artisan setup](installation.md#4-let-artisan-configure-laravel).

```bash
php artisan larabind:setup
php --ri larabind
```

The package declares `LaraBind\Laravel\LaraBindServiceProvider` for Composer
discovery. Register it explicitly only if your application disables discovery.
The default backend, Laravel bundle settings and PHP extension entry are
configured for you. Start a new worker after setup.

## Import a service

For the echo bundle, add this route to `routes/web.php` in a local test application.

```php
use Illuminate\Support\Facades\Route;
use Rust\Services\AppService as RustApp;
use Go\Services\AppService as GoApp;

Route::get('/native-greeting', fn () =>
    GoApp::echo(RustApp::echo('Hello Laravel'))
);
```

A GET request should return `Hello Laravel`. Laravel still handles middleware, authorization, cookies, validation and rendering. In a real controller, authorize the action before calling Native. Return the resulting data through your existing response or Inertia page.

## How names work

Each native module or package contributes a typed service. For example,
a Rust module named image with a process_image function produces
Rust\Services\ImageService::processImage(). A Go package named payment
with Verify produces Go\Services\PaymentService::verify(). Import the
class normally. Both calls use the Laravel container and release their
temporary resources when they return. The service files ship with the
signed application bundle. Older bundles retain their scoped API.

## Lifecycle

The container resolves exported PHP services per invocation. The provider closes a resolved runtime at application termination. For application tests you can substitute an implementation of Native through the container. Replayed FPM requests exercise worker reuse with fresh application boots. Persistent application servers need separate validation.

Next, read about [database operations](database.md) and [queued jobs](jobs.md).

## Custom configuration

If you need an alternative backend, explicitly bind
`LaraBind\VerifiedBackend` in your application service provider. Use the
[administrator installation](backends.md) for FFI. Applications managing
their own config/larabind.php should set bundle to the immutable directory
and sha256 to the trusted index digest. Optional cause_codes maps exact PHP
exception classes to public codes. Automatic setup refuses to replace a
custom file.
