# Testing

Run Rust tests through Cargo, Go tests through its native runner and PHP tests through Pest or PHPUnit. Generate conformance fixtures from the ABI and type contracts. Cross-language runs verify caller and callee for all six directions, chain calls, attest same-process execution and compare backend behavior where both declare the capability.

| Area | Required evidence |
| --- | --- |
| ABI and types | Compatible and incompatible handshakes, layout, stable generation, valid round trips, rejected conversions and documented mapping edge cases |
| Memory and callbacks | Allocation counters and leak checks, retained and expired references, wrong owner context, malformed metadata and callback teardown |
| Worker lifecycle | Actual CLI and supported web SAPI, repeated and concurrent requests, fork/init order, worker recycle and fail-fast artifact loading |
| Failure | Propagated nested errors, recoverable handler failures, cancellation and worker recovery for fatal cases in supervised test runs |
| Laravel and database | Real container, routing, middleware, auth/session, worker/scheduler fixtures, mocking via proxies and transaction assertions |
| Tooling and release | Deterministic bindings, last successful build on watcher failure, clean locked build, cross-target artifact smoke test on compiler-free host |

Use applicable fuzzing, sanitizers, race diagnostics and cgo checks in CI. Isolated test subprocesses are permitted as a test harness for crash handling. The interoperability calls under test remain in-process. Publish the supported matrix and identify skipped cases explicitly.

## Replaying local acceptance

For maintainer tests, install the locked fixture with `composer install --working-dir=tests/laravel` and build the scanners.

```sh
cargo build --locked --manifest-path tools/bindings/rust/Cargo.toml
mkdir -p tools/bindings/go/target
go build -o tools/bindings/go/target/larabind-go-discover tools/bindings/go/main.go
```

From the checkout root run the following on the development host. The combined runner requires the configured language package caches and a matching CLI and CGI PHP installation.

```sh
LARABIND_BUILD_SPLIT=1 sh tests/interop/build.sh
python3 tests/acceptance.py
php -d ffi.enable=false tests/interop/ffi_disabled.php
python3 tests/interop/packaging.py --profile release
python3 tests/interop/sdk.py
python3 tests/interop/install_sdk.py
python3 tests/interop/fpm.py --backend extension
python3 tests/interop/fpm.py --backend ffi
python3 tests/bindings/release_fpm.py
python3 tests/laravel/drivers.py
python3 tests/performance/directions.py --workers 4
python3 tests/performance/compare.py
```

The SDK test reads committed sources. The FPM tests require a matching PHP_FPM executable. The driver tests need disposable cluster tools and both PDO extensions. Only the comparison harness starts HTTP baselines. Run [official framework probes](../tests/feasibility/laravel/README.md) separately. See the [Linux fixture](../tests/interop/README.md) for the container build.

### C boundary sanitizers

For Clang, set CC to the absolute path of an executable wrapper containing the following lines, then run `CARGO_TARGET_DIR="$PWD/target/sanitizers" sh tests/abi/run.sh`. Only the C harness and C host allocation fixture are instrumented. The Rust core is a normal Cargo build.

```sh
#!/bin/sh
exec clang -fno-omit-frame-pointer -fsanitize=address,undefined -fno-sanitize-recover=all "$@"
```

For stricter Go pointer checks, build the interop provider with GOEXPERIMENT=cgocheck2 and CGO_ENABLED=1, then repeat both CLI checks from [the interop guide](../tests/interop/README.md). Use a separate artifact directory via LARABIND_TEST_ARTIFACTS to leave the normal test build intact.

### Laravel FPM workers

After tests/laravel/build.py and the host build, run
`python3 tests/laravel/fpm_workers.py` with PHP_FPM pointing at the matching
FPM executable. The local fixture uses extension, dynamic FFI and OPcache
preload. Each sends 120 Laravel requests through three worker generations,
including authorization failures and fresh and returning sessions. A policy
probe takes one additional request in the restricted pool. The kernel boots
per request. Octane and browser rendering need separate validation.

### Package examples

After building the scanners and CLI backends run `python3 tests/package_guide.py`
to create and exercise a plain mixed project from a directory containing a
space. Run `python3 tests/manual.py` to validate local guide links and JSON,
lint the PHP service, compile the Go example and Rust fixture imports, and
execute the Rust map example. Application-specific controller, billing and
deployment snippets require the application's own declarations and settings.

### Docusaurus and release setup

The new package manual lives in website/docs. Run npm ci and npm run build
in website, then python3 tests/site_docs.py from the repository root.
The site test checks static routes and assets, Composer naming, JSON, shell
and PHP syntax, and the absence of native compilation commands. The
package_guide.py replay executes the PHP first-call sample with no tools on
PATH and checks digest rejection. Release engineering prepares fixtures
before the simulated application installation.

The combined acceptance runner includes tests/laravel/release_setup.py.
It exercises real Artisan installation against private, disposable INI files.
Do not point the fixture at a production PHP configuration.

## Redis and Horizon acceptance

Prepare the Laravel test bundle with tests/laravel/build.py. Install the
isolated locked dependencies with
`composer --working-dir=tests/horizon install --no-scripts --no-plugins`.
Pull the official Redis image pinned by digest in tests/horizon/run.py.
Run `python3 tests/horizon/run.py` with Docker available. Each disposable
instance binds only to a random loopback port with a fresh credential.
The applications exchange ordinary Laravel jobs. Native calls happen in
the queue worker through the ABI. The test does not start a dashboard.
