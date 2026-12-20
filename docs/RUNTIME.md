# Runtime lifecycle

## Worker state

Discover and verify configured artifacts. Initialize runtimes in a supported order and negotiate the backend capabilities. Publish an immutable registration generation atomically after successful validation. Cache stable dispatch metadata per worker. Initialize native runtimes at a worker-safe point under fork-based SAPIs. See the tested FPM policies below. Recycle workers for native version changes after draining active calls, particularly where the Go runtime or native callbacks can outlive a module.

## Request state

Bind a fresh scope to the owning interpreter or execution context. Expose current request, config, container, auth and session via host capabilities. Mutable PHP state remains authoritative while transferable snapshots are explicitly values with defined freshness. A request handle cannot be reused after termination. Queue invocations get a new job context and rehydrate authorized data under Laravel's rules. Test concurrent requests and persistent worker reset.

## Backends

| Function | Extension target | FFI target |
| --- | --- | --- |
| Scalar calls and compatible buffers | Yes | Yes, when available in the real host SAPI |
| Safe synchronous PHP callbacks | Required | Demonstrate before enabling |
| Zend object and lifecycle integration | Preferred implementation | Only capabilities proven through safe PHP wrappers |
| Background access to PHP state | Owner-context dispatch if supported | Same restriction, with capability checks |

Detect FFI policy before use. Its default preload policy can yield different results in CLI and web workers. Never silently change server configuration or relax capability requirements. [PHP FFI configuration](https://www.php.net/ffi.configuration.php).

CLI and isolated opt-in FPM evidence support synchronous callbacks under both tested backends. Extension evidence also covers PHP exit, a guarded nested Zend bailout, and a normal follow-up request in the same worker. Backend support claims follow the [compatibility matrix](COMPATIBILITY.md).

## Tested PHP 8.5.12 NTS boundaries

| Host | Observed behavior | Operational limit |
| --- | --- | --- |
| CLI | Both backends passed synchronous callbacks and panic fixtures. Explicit ffi.enable=false denied dynamic loading. | CLI success does not establish web policy. |
| FPM extension | Guarded PHP exit, memory-limit bailout, next-request recovery and worker recycling passed. | Other fatal conditions may end the process. Do not retry partial calls automatically. |
| FPM FFI | Explicit enablement passed callbacks and recycling. Both false and preload denied FFI::cdef during a request. | Fixed preloaded scope passed in a dedicated pool. No fatal recovery guarantee. |
| Long-running PHP | Repeated request simulations and database queue jobs passed with fresh scopes. | Recycle workers to change generated classes or native images. Octane and Horizon remain unverified. |

The extended FPM harness closes the FastCGI client after receiving binary data. With ignore_user_abort temporarily enabled, PHP can check connection_aborted after each flush and release the reader before returning. Both backends passed a subsequent request in the same worker. This evidence covers the test endpoint on macOS. Proxy buffering and abrupt process termination can prevent detection.

Run `python3 tests/interop/fpm.py --backend extension --extended` and repeat with `--backend ffi`. The disposable workers receive their own explicit policies. The test never changes persistent PHP settings.

## Restricted FPM scope

Use a dedicated trusted FPM master. Provision a read-only header containing
`#define FFI_SCOPE "LARABIND_HOST_V1"` and `#define FFI_LIB "/absolute/verified/host.dylib"`
followed by the matching host.ffi.h. Verify the shared library and header before
startup. Set ffi.enable=preload, ffi.preload to that header and opcache.preload
to the absolute path of php-ffi/PreloadedHost.php. Enable OPcache. Construct
`FfiBackend::preloaded()` inside the worker and close it after use. Only the
host library and PHP definitions belong in preload. Load trusted application
modules after fork. Restart the master to replace the host or declarations.
This policy still grants native module access to the application.
