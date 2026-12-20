#!/bin/sh
set -eu
cd "$(dirname "$0")/../../.."
root=$PWD
out="$root/target/laravel"
mkdir -p "$out"
cargo=${CARGO:-cargo}
go=${GO:-go}
case "$(uname -s)" in
    Darwin) suffix=dylib ;;
    Linux) suffix=so ;;
    *) printf '%s\n' 'Laravel fixture targets macOS and Linux.' >&2; exit 1 ;;
esac

CARGO_HOME="${CARGO_HOME:-$out/cargo}" CARGO_TARGET_DIR="$out/rust" \
    "$cargo" build --locked --manifest-path tests/feasibility/laravel/rust/Cargo.toml
cp "$out/rust/debug/liblarabind_laravel_rust_probe.$suffix" "$out/rust-framework.$suffix"
(
    cd tests/feasibility/laravel/go
    GOTOOLCHAIN=local CGO_ENABLED=1 GOMODCACHE="${GOMODCACHE:-$out/gomod}" \
        GOCACHE="${GOCACHE:-$root/target/interop/go-cache}" "$go" build -mod=readonly \
        -buildmode=c-shared -o "$out/go-framework.$suffix" .
)
