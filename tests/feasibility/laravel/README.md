# Official framework feasibility

Build the [plain interoperability fixture](../../interop/README.md) first. From the repository root, use Rust 1.100 or later, Go 1.27 or later, and the platform C toolchain.

```sh
PATH="$HOME/.cargo/bin:$PATH" GO="$HOME/sdk/go1.27.5/bin/go" sh tests/feasibility/laravel/build.sh
for mode in rust go both; do
    php -d extension="$PWD/target/interop/larabind.so" tests/feasibility/laravel/check.php extension "$mode"
    php tests/feasibility/laravel/check.php ffi "$mode"
done
```

The fixture locks official Laravel Rust 0.3.0 with default features disabled and official Laravel Go v0.3.0. The pinned packages each contain an MIT license. A PHP-hosted export calls Laravel Rust's public `Str::slug` trait method or Laravel Go's `str.Slug`. The test verifies UTF-8 and empty input and compares the native PID with the invoking PHP process. The combined run loads both shared libraries into the same PHP host. These checks validate the named upstream library APIs. Framework startup, providers, routing, ORM participation and other upstream features have their own compatibility gates.

## Shared transactions

Build the plain interoperability fixture and install the locked PHP fixture dependencies with Composer. Run from repository root.

    composer --working-dir=tests/feasibility/laravel/transactions install --no-interaction --no-scripts --no-plugins
    php -d extension="$PWD/target/interop/larabind.so" tests/feasibility/laravel/transactions/check.php extension
    php tests/feasibility/laravel/transactions/check.php ffi

The fixture needs PDO SQLite and uses a temporary local database. Rust and Go call exported PHP operations using the same Illuminate connection and PDO transaction. An independent PDO connection checks visibility, the commit, full rollback after a Go failure and nested savepoint rollback. The fixture also asserts separate-connection rejection before a write and rejects an expired transaction even while its object token is retained.
