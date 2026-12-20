---
title: PHP API reference
sidebar_label: PHP API
---

The classes below use the LaraBind namespace unless a subnamespace is shown. Load the Composer autoloader before use.

## Runtime

| Entry point | Purpose |
| --- | --- |
| `Bundle::open($backend, $directory, $expectedSha256, $resolver, $causeCodes)` | Verify a generation and create a Runtime. Supply the trusted pin. Resolver and cause map are optional. |
| `Runtime::scope($operation)` | Call a closure with the integer context. Return its value and leave the scope on success or failure. |
| `new Generated\Bindings($runtime, $context)` | Create the typed caller for the currently loaded generation. |
| `Runtime::profile($operation)` | Collect per-export PHP dispatch counters, failures, nesting and inclusive time for a closure. |
| `Runtime::close()` | Release host resources after the final operation. |

### Low-level operations

Use these only for a declared ABI contract. Prefer generated bindings for application calls.

| Method | Contract |
| --- | --- |
| `register($id, $name, $tags, $result, $callback)` | Register a PHP callback on a trusted runtime before invoking it. Match parameter and result tags exactly. |
| `invoke($context, $id, $args)` | Dispatch an array of Value instances and receive a Value. |
| `hold($context, $type, $object)` | Obtain a scoped handle to a PHP-owned object. |
| `resolve($context, $type, $handle)` | Resolve the PHP object only in its valid owner context. |
| `retain` and `release` | Balance ownership within the live scope, passing context, type and handle. |
| `isActive($context)` | Check whether the runtime still owns the active scope. |

## Laravel

| Class | Use |
| --- | --- |
| `Laravel\Native` | Inject and call scope with a closure receiving generated Bindings. |
| `Laravel\NativeTask` | Extend for queue delivery and implement execute with typed Bindings. |
| `Laravel\Transfer` | Convert an UploadedFile into a bounded StreamedResponse. |
| `Laravel\SharedTransaction` | Run a PHP-owned transaction and check a token when executing delegated work. |
| `Laravel\EloquentGateway` | Register approved model and relation operations. |

## Backend and failure types

ExtensionBackend and FfiBackend implement VerifiedBackend. Select one using [PHP configuration](backends.md). NativeFailure exposes status, language, nativeCode, traceId, frames and causes. Detailed frames are limited to observed call boundaries. A native-only path may have incomplete trace information.

## Release files

The native interface uses ABI 1.2. Preserve the exact manifest, generated callers and signed library set. Export IDs identify signatures and can change between releases. Do not persist them as application identifiers.

## Failure diagnostics

`LaraBind\NativeFailure` carries status, language, nativeCode, traceId,
frames and causes. With the current host, dispatchPath gives up to 32
numeric export IDs for the last failing chain. Resolve them against the
matching release manifest. The path can include a handled failure when
the caller later returns the same status. Older hosts may return an empty
list. Keep diagnostic IDs in internal logs and avoid logging user data.
