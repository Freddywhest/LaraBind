# Compatibility matrix

Validation below records the tested subset of capabilities. A candidate is an intended test target. Deferred rows remain in scope for evaluation. Test evidence must name OS and version, CPU, libc or deployment minimum, PHP patch and module API, SAPI and NTS/ZTS, backend and FFI policy, framework versions, compiler versions, artifact build ID and exercised capabilities.

| Platform | PHP / SAPI | Framework | Extension | FFI |
| --- | --- | --- | --- | --- |
| Apple Silicon macOS 27.0.1 arm64 | PHP 8.5.12 NTS CLI, module API 20250925 | Plain PHP, Rust 1.100.1 and Go 1.27.4 | Passed six directions, scalar/binary conversion and recoverable errors | Passed same CLI fixture under permitted FFI policy |
| Apple Silicon macOS 27.0.1 arm64 | PHP 8.5.12 NTS FPM, module API 20250925 | Plain PHP, Rust 1.100.1 and Go 1.27.4 | 120 all-direction requests across three worker generations. Guarded PHP exit and bailout passed. | 120 all-direction requests across three worker generations with explicit per-process FFI enablement. Fatal callback semantics remain unvalidated. |
| Apple Silicon macOS arm64 | PHP 8.4 NTS CLI | Plain PHP initially | primary six-direction candidate | basic calls plus independently proven callbacks |
| Apple Silicon macOS arm64 | PHP 8.4 NTS FPM, if available | Plain PHP initially | lifecycle candidate | Explicit configuration and preload/worker checks |
| Linux glibc x86-64 | PHP 8.4 NTS CLI and FPM | Plain PHP initially | cross-platform and production-SAPI candidate | Validate independently in CLI and FPM |
| Linux AArch64 ELF, Debian 13 glibc 2.41 (Docker Desktop arm64 VM) | PHP 8.5.12 NTS CLI and FPM, module API 20250925 | Plain PHP, Rust 1.100.1, Go 1.27.5, GCC 14.2.0 | Passed release ABI and all six directions in both layouts, 120 requests over three worker generations per layout, guarded PHP exit/bailout and relocated CLI load | Passed release CLI and 120 opt-in FPM requests over three worker generations per layout, relocated CLI load and configured denial |
| Linux glibc arm64 | PHP 8.4 NTS CLI and FPM | PHP and Laravel | Deployment validation candidate | Same, subject to SAPI policy |
| macOS arm64 and Linux glibc x86-64 | PHP 8.4 NTS CLI and FPM | Laravel PHP 13.46.0 candidate | Laravel feature tests, with early feasibility fixtures | Feature-by-feature smoke tests |
| Apple Silicon macOS 27.0.1 arm64 | PHP 8.5.12 NTS CLI | Official Laravel Rust 0.3.0 and Laravel Go v0.3.0 | Public slug APIs passed Rust-only, Go-only and combined | Same three CLI modes passed under permitted FFI |
| Apple Silicon macOS arm64 | PHP 8.5.12 NTS CLI | Laravel 13.46.0, Horizon 5.52.0, Predis 3.8.2 and Redis 7 | 260 completions per Redis and Horizon worker recovery test | Same interrupted worker, retry and scoped-service checks passed |
| Apple Silicon macOS arm64 | PHP 8.5.12 NTS CLI | Laravel Rust and Go 0.3.0, dedicated SQLite databases | Native migration history, interruption between owners and replay passed | Same ownership and integrity checks passed |
| Other PHP minors, ZTS, Octane, Apache module, musl, Windows, Intel macOS | By host | By case | Deferred pending explicit evidence | Deferred pending explicit evidence |
| Host disallowing extension and FFI | Any | Any | Unavailable | Unavailable |

PHP 8.5.12 is the inspected local candidate. PHP 8.4 rows describe historical investigation targets. The current Composer package requires PHP ^8.5. A tested PHP version does not establish a supported version floor. Record exact patches when selecting test environments. Laravel PHP 13.46.0 declares PHP ^8.3. [Packagist metadata](https://packagist.org/packages/laravel/framework).

## Official framework dependency verification

Snapshot checked 2026-12-10. The pinned prototype validates specific APIs listed in the matrix. Installer version support requires its own tests.

| Mode | Verified package, version, license and toolchain requirement | LaraBind gate |
| --- | --- | --- |
| Official Laravel Rust | Cargo package `laravel-rust` 0.3.0, library import `laravel`, MIT, Rust 1.99 minimum. [Published crate](https://docs.rs/crate/laravel-rust/0.3.0), [tagged manifest](https://github.com/laravel/rust-framework/blob/v0.3.0/Cargo.toml). | Compile and invoke a public upstream API without starting a server. Record features and exact transitive resolution. |
| Official Laravel Go | Go module `go.laravel.com` v0.3.0, MIT, Go 1.27 minimum. [Tagged module manifest](https://github.com/laravel/go-framework/blob/v0.3.0/go.mod), [upstream license](https://github.com/laravel/go-framework). | Compile via cgo and invoke a public upstream API without starting a server. The pinned Go module archive contains the MIT license. Review locked dependencies before wiring installation. |
| Plain native modules | Application Cargo crates or Go packages using standard manifests. No official framework dependency required. | Test Rust-only, Go-only, and both together. |

Before implementing each installation path, recheck tagged and registry metadata, supported version constraints, licenses and redistribution obligations. Require passing fixtures on applicable platform/SAPI/backend rows for individual and combined modes. Record the confirmed pins, checksums, features and compatibility evidence.

See the [Linux arm64 release log](../tests/interop/results/linux-arm64-release.log) and the [replay command](../tests/interop/README.md#linux-elf-release-validation). The release fixture resolves local ELF dependencies by name and relative RUNPATH. The tested bundle is a fixture, with production packaging and verification covered by later gates.

## Development wizard pins

The Laravel Rust 0.3.0 crates.io index checksum matched the lock. The registry package declares MIT and Rust 1.99. The Laravel Go v0.3.0 module proxy manifest declares go.laravel.com and Go 1.27. Its tagged LICENSE.md and the pinned module archive identify MIT. The wizard delegates resolution to Cargo and Go Modules and checks the selected pins before activation. Development setup references the adapters in the current checkout.

Laravel 13.46.0 and Inertia Laravel 3.8.0 passed the [CLI and CGI feature fixture](../tests/laravel/feature.php) on Apple Silicon PHP 8.5.12 NTS with the extension and opt-in FFI. FfiBackend::open retains up to 16 distinct library and declaration combinations per PHP execution to keep field type metadata alive.

The [independent SQLite ORM fixture](../tests/laravel/orm/run.py) passed public Laravel Rust and Go model creation and retrieval through generated PHP imports on Apple Silicon PHP 8.5.12 CLI extension and FFI. Eloquent read the committed records. Shared transactions still require the PHP-owned connection.

Apple Silicon PHP 8.5.12 NTS PHP-FPM passed the [release upgrade and rollback fixture](../tests/bindings/release_fpm.py) for the extension and opt-in FFI with generated Rust and Go providers.

Shared PHP-owned Eloquent transactions passed SQLite, PostgreSQL 18.4 and MariaDB 12.0.2 on Apple Silicon PHP CLI 8.5.12 through both backends. See [driver reproduction](../tests/laravel/drivers.py).

## LaraBind local validation on 2026-12-19

These checks cover the specified fixtures. Release support windows remain pending.

| Target | Host | Result |
| --- | --- | --- |
| Apple Silicon macOS arm64 | PHP 8.5.12 NTS, API 20250925 | SDK relocation with extension and FFI passed. FPM passed 120 requests per backend over three worker generations and separate release pool rollback. |
| Linux arm64 trixie | PHP 8.5.12 NTS, native Docker build | Extension and FFI passed CLI, SDK relocation, split and aggregate worker lifecycle. The separate Neoverse N1 cross-build passed FFI. |
| Linux x86-64 under Docker emulation | PHP 8.5.12 NTS CLI | Cross-built host and providers passed six directions through both FFI and a matching extension compiled inside the container. |
| macOS x86-64 under Rosetta | Cross-built C host, Rust and Go providers | ABI, callbacks, native forwarding and stale context passed. PHP not exercised. |

Toolchains included Rust 1.100.1, Go 1.27.5 and Zig 0.17.0 for Linux cross builds. See [cross build constraints](../tools/cross.py).

Apple Silicon macOS PHP 8.5 NTS FPM passed both dynamic and [preloaded FFI](RUNTIME.md#restricted-fpm-scope) with the CLI interoperability fixture. Other preloading configurations remain unverified.

The Linux arm64 glibc 2.41 container also passed the three extended native FPM configurations on PHP 8.5.12 NTS. The [Laravel kernel FPM suite](TESTING.md#laravel-fpm-workers) passed on Apple Silicon macOS PHP 8.5.12 NTS.

The arm64 Linux container and Apple Silicon macOS passed the explicit PHP reader generation and public PHP cause code cases through extension and dynamic FFI. The native Linux replay used the release conformance providers.
