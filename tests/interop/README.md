# Integrated interoperability fixture

From repository root, use the installed C compiler, matching PHP headers and a cgo-enabled Go compiler.

```sh
SDKROOT="$(xcrun --show-sdk-path)" CARGO="$HOME/.cargo/bin/cargo" \
  GO="$HOME/sdk/go1.27.5/bin/go" sh tests/interop/build.sh
php -d extension="$PWD/target/interop/larabind.so" tests/interop/check.php extension
php tests/interop/check.php ffi
```

Omit the Xcode SDK variable on Linux. The build targets macOS and Linux. Current runtime evidence is in the [compatibility matrix](../../docs/COMPATIBILITY.md). FFI must be available in the test SAPI. The Rust panic hook writes one expected diagnostic per CLI run. The test then verifies translation and a successful follow-up call.

Each backend loads the same core and modules. The fixture checks all six directed PHP, Rust and Go edges through real registered exports. Every scalar leaf and forwarding hop checks the PHP PID, and each route has an expected result. The fixture also checks binary data including embedded NUL and empty buffers, scalar tags, invalid UTF-8 and mismatched tags, nested PHP errors, caught Rust/Go panics, recovery and stale scope rejection.

## PHP-FPM lifecycle fixture

After building, point the harness at the matching PHP-FPM binary.

    PHP_FPM=/opt/homebrew/opt/php/sbin/php-fpm python3 tests/interop/fpm.py --backend extension
    PHP_FPM=/opt/homebrew/opt/php/sbin/php-fpm python3 tests/interop/fpm.py --backend ffi

The harness starts a disposable worker bound to an owner-only local Unix socket for FastCGI ingress. It runs 120 six-direction requests per backend and requires at least three FPM worker generations. FFI mode enables FFI in the temporary process only. Extension mode additionally tests a nested PHP exit and an intentional memory-limit Zend bailout. Each native edge continues to use the same in-process dispatch path. No persistent FPM configuration is edited.

The fixture also exercises ABI 1.1 retained PHP objects. It asserts reference identity and mutation across Rust and Go, explicit final release, scope teardown, and rejection of stale or incorrectly scoped handles.

## Split-library feasibility

Prefix the build command with LARABIND_BUILD_SPLIT=1 and the CLI and FPM test commands with LARABIND_SPLIT=1. Two Rust and two Go shared libraries are loaded into each worker. The test checks unique exports, cross-library calls, duplicate rejection and a Go GC during dispatch. The FPM runs exercise loading after fork and repeated worker replacement.

ABI 1.2 native-store checks run through the same CLI and FPM fixtures. Drop counts and store sizes verify explicit release, failed-call cleanup, and context expiry. Rust and Go each invoke the other owner’s operation on a retained token.

## Equivalent packaging comparison

Build the basic fixture first. Then from the repository root run:

    SDKROOT="$(xcrun --show-sdk-path)" CARGO="$HOME/.cargo/bin/cargo" GO="$HOME/sdk/go1.27.5/bin/go" python3 tests/interop/packaging.py

The comparison builds equal export sets with two or four application libraries. It reports two fresh compiler-cache builds and 12 paired fresh-process CLI samples per backend and layout, plus size and symbol counts. The same artifacts can be exercised in FPM by setting LARABIND_LAYOUT to aggregate or split for each backend's harness command.

### Release profile

Set LARABIND_PROFILE=release for both the host build and packaging comparison. The host uses an optimized Rust core and C bridge, and the Go shared libraries are built with symbol and DWARF stripping. The profile selects build flags, while the fixture paths remain under target/interop. Rebuild before switching profiles.

    export SDKROOT="$(xcrun --show-sdk-path)"
    export CARGO="$HOME/.cargo/bin/cargo" GO="$HOME/sdk/go1.27.5/bin/go"
    export LARABIND_PROFILE=release
    sh tests/interop/build.sh
    sh tests/abi/run.sh
    python3 tests/interop/packaging.py
    php -d ffi.enable=false tests/interop/ffi_disabled.php
    php -d ffi.enable=false -d extension="$PWD/target/interop/larabind.so" tests/interop/check.php extension

With release artifacts in place, set LARABIND_LAYOUT=aggregate and then LARABIND_LAYOUT=split for the two FPM backend commands above. The ABI runner injects recoverable host allocation failures and checks final allocation counts.

## Linux ELF release validation

From the repository root, build the isolated toolchain image and run the fixture without a container network.

    docker build --platform linux/arm64 --progress=plain -f tests/interop/Dockerfile.linux -t larabind-phase1-linux:arm64 .
    docker run --rm --network none --platform linux/arm64 larabind-phase1-linux:arm64

The fixture asserts ELF64 shared objects for the selected target, relative Linux runtime linker paths, the six call directions under both backends and lifecycle coverage for both layouts. It also checks that the extension and FFI load an aggregate release copied to a temporary directory whose name includes spaces. The test verifies the library resolutions through ldd and runs without LD_LIBRARY_PATH. FPM uses only a local ingress socket for the test harness. [Tested environment and results](results/linux-arm64-release.log).

## Intel cross-build checks from Apple Silicon

With the [cross-build requirements](../../tools/cross.py), Rosetta and Docker x86-64 emulation available, run the following from the checkout root.

```sh
python3 tools/cross.py darwin-amd64
python3 tools/cross.py linux-amd64
docker build --platform linux/amd64 -t larabind-local:amd64-ffi - < tests/interop/Dockerfile.ffi
sh tests/interop/intel.sh
```

The Darwin test uses a C callback and does not exercise a PHP executable. The Linux image compiles a matching PHP extension against the cross-built host, runs it and uses PHP FFI against the same libraries. Network access is only required for building the image. Each test process calls its native providers locally.
