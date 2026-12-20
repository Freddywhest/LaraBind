# Build and deployment

Support local, target-compatible CI and cross-compilation workflows. Detect the development target. Use an explicit production target and toolchain. Build Rust and Go modules plus extension or FFI artifacts as appropriate. Go cgo cross-compilation needs a target C toolchain. Rust native dependencies and PHP headers also require target-compatible toolchains, libraries and linkage. [Go cgo documentation](https://pkg.go.dev/cmd/cgo).

Artifact identity should include OS, CPU, libc or OS runtime, deployment minimum, PHP extension API and thread-safety mode when applicable, build profile, module versions, ABI, capabilities and binding digest. A verified manifest must reject incompatible or stale artifacts before load. Prefer immutable artifact locations, checksums and production signing/provenance. Strip release packages as appropriate and retain symbol artifacts separately for diagnosis.

Store native build outputs in release storage, CI artifacts or registries. Keep application source, manifests and lock data in Git. The deployment bundle contains selected native artifacts and generated bindings. Runtime hosts need a compatible PHP SAPI, extension or permitted FFI, and required dynamic dependencies. Production installation must work without Rust, Go or C compilers. Shared hosts that disallow both backends are unsupported for native execution.

Candidate matrix includes development macOS and deploy targets for Linux x86-64 and ARM64. Windows and other targets require independent validation before listing them as supported. Document exact libc, toolchain, PHP and Laravel versions and verification commands. Test the artifact in the actual runtime SAPI with no development toolchains. Roll forward or back by switching a verified bundle and recycling workers. Retain the prior bundle until the new workers pass smoke tests.

Use the [compatibility matrix](COMPATIBILITY.md) for exact support claims.

Aggregate application packages into one shared library per enabled native language. Preserve module identities and export IDs inside the artifact. Worker replacement remains the upgrade boundary.

## Local release installation

Run `python3 tools/bindings/install.py /path/to/release --sha256 TRUSTED_INDEX_DIGEST --output /path/to/runtime --extension /path/to/larabind.so`. Use --ffi-library and --ffi-header for FFI. Supply --php-bootstrap when the application declares PHP exports. Obtain the SHA-256 digest from a trusted release channel. Keep the source immutable and destination writable only by the deployer.

The installer requires Python 3.11+, PHP, the host backend and the LaraBind tool checkout. It copies indexed files from an existing release, checks file integrity and OS/CPU, starts a fresh verification process at the deployed location, then replaces current.json. Reinstall the earlier trusted bundle to roll back. Restart workers separately. Build the application with --release on a compatible builder. This command covers application bundles. Host distribution, minimum platform versions, production key management and production pool coordination remain open.

Pin each worker pool to an immutable directory and trusted digest at process start. Verify the candidate through its normal request entry point before admitting traffic. Keep the previous pool available until the replacement is healthy, then drain it. To restore a previous generation, verify and install the earlier release and start a fresh pool pinned to it. See the [FPM rollback exercise](../tests/bindings/release_fpm.py).

### Signed application installation

For signed deployments always supply both `--public-key /trusted/release.pub` and `--signature /incoming/bundle.sig` in addition to the trusted SHA-256 pin. Pin the 32-byte raw Ed25519 public key independently of incoming files. Sign the exact bytes of bundle.json on a controlled builder and supply the raw 64-byte detached signature. PHP sodium verifies those bytes before staging. The signed index binds the individual file digests. A missing half of the pair fails closed. Omitting both retains digest-only installation for existing workflows. Enforce required flags in deployment configuration. Keep keys and key rotation outside the bundle. This check does not authenticate the separately supplied PHP runtime, extension, bootstrap or FFI host.

### Local native SDK

Run `python3 tools/package_sdk.py target/larabind-sdk.tar.gz` from a trusted checkout with Python 3.12+, Cargo, a C compiler and matching PHP development headers. macOS also requires install_name_tool and codesign. The builder takes the committed SDK sources from HEAD and builds the host for the local platform. To transfer the same source snapshot to an offline builder, run the following in the project root.

```sh
git archive -o target/sdk-source.tar HEAD LICENSE include adapters php-extension php-ffi core
python3 tools/package_sdk.py target/larabind-sdk.tar.gz --source target/sdk-source.tar
```

Only use a trusted source archive. The revision field is metadata. Verify the archive digest through a trusted channel before extracting. Keep the lib directory together. Point the extension option to lib/larabind.so or supply lib/host.ffi.h with lib/host.dylib on macOS or lib/host.so on Linux. Use a matching PHP version, module API and thread safety mode. The sdk.json file records those build properties and individual file hashes. macOS local ad hoc signing does not establish publisher identity. Production signatures and platform minimums remain open.

After building conformance providers, run `python3 tests/interop/sdk.py`. This creates a fresh archive and verifies it from an unrelated temporary directory. The test supplies two application providers separately.

### Compiler-free SDK installation

Run this on a matching trusted host with Python 3.12+, the tools checkout and PHP CLI. Use a new directory under a private parent and obtain the public key and SHA-256 pin independently of the incoming archive.

```sh
python3 tools/bindings/install_sdk.py sdk.tar.gz --output /private/releases/sdk-1 \
  --sha256 "$SDK_SHA256" --public-key /trusted/release.pub --signature sdk.tar.gz.sig
```

The raw Ed25519 detached signature covers the exact compressed archive. Supplying neither signature option selects digest-only mode. Use both for signed deployments. The installer verifies the bytes before extraction, caps compressed and extracted data at 128 MiB each, checks file inventory, target OS and machine, exact CLI PHP version, module API and thread mode. A separate PHP process must load the extension and open and close a host successfully. Only then is the staged directory renamed into place. No existing worker or php.ini is changed. Check the actual worker SAPI and FFI policy separately.

## SDK build evidence

The sdk.json provenance field records SHA-256 digests of the exact input Git archive and packaging script, the Cargo, Rust and C compiler version output, and names, versions and declared licenses from the locked SDK Cargo graph. The SDK builder stops on a non-local Cargo source or a missing license declaration. Review and approve notice handling before adding dependencies. The source-only Go adapter records its module name, language level and project license. New requirements, replacements and exclusions stop packaging pending review. The builder needs Go for offline go.mod inspection plus otool on macOS or readelf on Linux. The dynamic_dependencies inventory lists direct library loads for the core, PHP host and extension. It excludes statically linked code, transitive system libraries, PHP packages and application modules. Verify the actual shipped notices and redistribution terms separately.

Retain the exact source tar and builder alongside the archive digest in the release workspace. Compare their hashes with the metadata covered by the archive signature. This is a builder-supplied record. A production release still needs an independently trusted build identity and signing key.

## Maintainer notice review

Run `python3 tools/notice_inventory.py path/to/rust path/to/go >target/notices.json`
from the package checkout for trusted source trees with populated local
caches. Both arguments are module directories. Use the application lockfile,
the host Rust target and a standalone Go module with its effective replacements.
The tool disables Go workspace discovery. Run `python3 tests/notice_inventory.py`
to check the collector using temporary packages.

The report records Cargo declarations, package-root notice file hashes,
explicit Cargo license files and missing evidence. Cargo metadata can include
build and development dependencies. Go includes modules supplying packages
to `go list -deps ./...`. Reconcile the report against each final binary,
including compiler runtimes, SDK, system libraries and Composer dependencies.
Review nested notices, upstream terms and local project licenses separately.
A hash alone cannot meet a text redistribution requirement. Preserve applicable
notices in the release and keep human review open until verified.
