---
title: Compatibility and release status
sidebar_label: Compatibility
---

**Pre-release · MIT license · Composer package `roddy/larabind`**

The PHP package declares PHP ^8.5 and Laravel Framework ^13.46. Installed SDK artifacts need an exact PHP version and ABI match even when Composer accepts a broader range.

| Target | Evidence | Limits |
| --- | --- | --- |
| Apple Silicon macOS, PHP 8.5.12 NTS | CLI, FPM, extension, dynamic and preloaded FFI, Laravel application and queue tests | Local validation |
| Linux arm64, glibc 2.41, PHP 8.5.12 NTS | Container CLI and FPM, extension and FFI, relocated SDK | Native fixture coverage, separate from Laravel application coverage |
| Linux amd64 | Emulated CLI extension and FFI probes | No native production qualification |
| Intel macOS | Translated C host and provider checks | PHP runtime unverified |

Windows, musl, ZTS, other PHP versions and persistent application servers require additional validation. Hosts that prohibit both the extension and FFI cannot load LaraBind.

## Feature boundaries

- **Frameworks.** The tested official Rust and Go integrations use version 0.3.0. The supplied bundle determines which APIs are available.
- **Database.** Shared Eloquent operations were exercised on SQLite, PostgreSQL and MariaDB. Independent native model persistence was exercised on SQLite.
- **Workers.** Database queue tests cover retries, batches and failures. Redis and Horizon worker tests cover imported calls and retry. Worker termination around commit was exercised with SQLite. Horizon is unverified.
- **Streaming.** Explicit reader contracts support generated PHP consumers. Automatic stream discovery and generated native consumers remain open.
- **Objects.** Scoped handles and transferred value methods are available in tested paths. General identity-preserving mutable receivers remain open.

Public downloads, production signing identity and a private reporting channel are pending. Keep vulnerability details private until a trusted channel is confirmed.

## Signed Artisan profiles

Local release tests on macOS arm64 with PHP 8.5.12 NTS exercised all
eight enabled combinations of plain, official and disabled Rust and Go.
Each test activated a signed local profile and invoked its services in
a fresh PHP process with no compilers on PATH. Official examples used
the upstream slug functions. These fixtures used disposable test keys.
Public package installation and other targets require separate verification.
