---
title: Diagnose a failed call
sidebar_label: Troubleshooting
---

Start with the PHP process that reported the failure. Record the backend, PHP version, worker type, bundle digest and safe error code. Avoid logging raw inputs.

| Symptom | Check | Action |
| --- | --- | --- |
| Composer cannot resolve roddy/larabind | Is the trusted local repository configured? | Use the supplied path repository and its declared version. Public distribution is pending. |
| Incompatible SDK target | Compare CPU, OS, PHP patch, API and thread safety | Obtain the matching precompiled SDK. |
| Extension loads in CLI only | Compare the web and CLI ini files and worker permissions | Enable the verified extension for the correct SAPI and restart it. |
| FFI scope unavailable | Verify OPcache, scope name and administrator preload files | Restart the dedicated master with the matching files. |
| Digest or signature mismatch | Check the exact artifact and release identity | Stop installation. Obtain a verified copy through the release provider. |
| Undefined generated method | Compare php/Bindings.php with the requested method | Select a compatible release and restart the worker. |
| Conversion rejected | Inspect the field path, width, encoding and optionality | Correct the caller data without silently truncating it. |
| Stale handle | Check runtime, owner and scope | Acquire the object again in a fresh scope. |
| Missing rollback | Check which physical connection wrote the row | Route dependent writes through the shared transaction gateway. |
| Partial stream | Check cancellation, deadlines, byte and item caps | Discard incomplete output and retry only when safe. |

## Inspect a failure

```php
try {
    $result = $native->scope($operation);
} catch (\LaraBind\NativeFailure $failure) {
    logger()->warning('Native operation failed', [
        'trace' => $failure->traceId,
        'language' => $failure->language,
        'code' => $failure->nativeCode,
    ]);
    throw $failure;
}
```

PHP callback failures can include a bounded list of safe cause categories. Map exact throwable classes to approved public identifiers in `larabind.cause_codes`. Use uppercase letters, digits and underscores starting with a letter, up to 48 characters. Never derive identifiers from request values.

A process crash may bypass PHP exception handling. Isolate the affected release, restore the last healthy pool and retain redacted diagnostic evidence for a private report.

## Configuration conflicts

- **No active php.ini**. Use `php --ini` to identify the loaded configuration. Supply `--ini=/absolute/path/php.ini` for a new file in an existing trusted directory.
- **Duplicate extension**. Check all scanned files. Keep one managed entry. Resolve any existing administrator-managed entry before using automatic setup.
- **Custom config file**. Keep existing custom settings and use the manual installation path. Automatic setup only replaces its own generated configuration.
- **Interrupted update**. Check the printed backup locations under the private .backups directory. A normal write failure restores earlier replacements. For a process interruption, compare the active files with the backups and restore the previous matching configuration before recycling workers. Staged verified artifacts may remain.

## Recognize an application rejection

A service can publish a stable error category for a Rust Result or Go
error. Catch `LaraBind\NativeFailure` and check `nativeCode` against the
contract for the installed release. A service may use a code such as
`NEGATIVE_AMOUNT`. Unmapped failures retain `RESULT_ERR` or `GO_ERROR`.
Do not parse the message for business logic. Rethrow unfamiliar failures
and allow the transaction to roll back before translating them to a response.

### Catch a specific failure

All PHP ABI failures remain catchable as `LaraBind\NativeFailure`.
Catch `LaraBind\HandleFailure` for stale references and
`LaraBind\ContextFailure` for invalid contexts. A provider error raises
`LaraBind\ExecutionFailure`. Its subclasses include `CallbackFailure` for
PHP-origin failures and `PanicFailure` for native PANIC codes. Use
`traceId` to correlate diagnostics. The bounded `dispatchPath` contains
export IDs, which you can look up in the matching manifest. A path alone
cannot tell you whether an intermediate service handled the original error.
