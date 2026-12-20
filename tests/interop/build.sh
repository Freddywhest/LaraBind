#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
out=$root/target/interop
mkdir -p "$out"
cargo=${CARGO:-cargo}
go=${GO:-go}
cc=${CC:-cc}
profile=${LARABIND_PROFILE:-debug}
case "$profile" in
    debug) cargo_profile=; cc_opt=-O0; go_ldflags= ;;
    release) cargo_profile=--release; cc_opt=-O2; go_ldflags="-s -w" ;;
    *) printf '%s\n' 'LARABIND_PROFILE must be debug or release.' >&2; exit 1 ;;
esac

case "$(uname -s)" in
    Darwin) ext=dylib; shared=-dynamiclib; core_ref="$root/target/$profile/liblarabind_core.dylib" ;;
    Linux) ext=so; shared=-shared; core_ref="$root/target/$profile/liblarabind_core.so" ;;
    *) printf '%s\n' 'Interop build currently targets macOS and Linux.' >&2; exit 1 ;;
esac

CARGO_TARGET_DIR="$root/target" "$cargo" build --locked --offline --workspace ${cargo_profile:+$cargo_profile}
(
    cd tests/interop/go
    GOTOOLCHAIN=local CGO_ENABLED=1 GOCACHE="$out/go-cache" \
        "$go" build -ldflags="$go_ldflags" -buildmode=c-shared -o "$out/go.$ext" .
)
case "$(uname -s)" in
    Darwin) set -- "$core_ref" "-Wl,-rpath,$root/target/$profile" ;;
    Linux) set -- "-L$root/target/$profile" -llarabind_core '-Wl,-rpath,$ORIGIN/../'"$profile" ;;
esac
"$cc" -std=c11 -Wall -Wextra -Werror "$cc_opt" "$shared" -fPIC -Iinclude adapters/php/host.c "$@" \
    -ldl -pthread -o "$out/host.$ext"
cp "$root/target/$profile/liblarabind_interop_rust.$ext" "$out/rust.$ext"
if [ "${LARABIND_BUILD_SPLIT:-0}" = 1 ]; then
    CARGO_TARGET_DIR="$out/split-rust" "$cargo" build --locked --offline \
        -p larabind-interop-rust --features split ${cargo_profile:+$cargo_profile}
    cp "$out/split-rust/$profile/liblarabind_interop_rust.$ext" "$out/rust-split.$ext"
    (
        cd tests/interop/go
        GOTOOLCHAIN=local CGO_ENABLED=1 GOCACHE="$out/go-cache" CGO_CFLAGS="${CGO_CFLAGS:-} -DPB_SPLIT_PROBE" \
            "$go" build -ldflags="$go_ldflags" -buildmode=c-shared -o "$out/go-split.$ext" .
    )
fi
# The ABI uses C stdint types supported by PHP's FFI parser. Remove only
# preprocessor directives and C++ linkage wrappers.
sed -e '/^#/d' -e '/^extern "C" {$/d' -e '/^}$/d' \
    include/larabind.h include/larabind_host.h > "$out/host.ffi.h"

php_config=${PHP_CONFIG:-php-config}
case "$(uname -s)" in
    Darwin) shared=-bundle; set -- -undefined dynamic_lookup "$out/host.$ext" "-Wl,-rpath,$out" ;;
    Linux) shared=-shared; set -- "-L$out" -l:host.so '-Wl,-rpath,$ORIGIN' ;;
esac
# php-config emits a whitespace-separated include flag list.
# shellcheck disable=SC2046
"$cc" -std=c11 -Wall -Wextra -Werror -Wno-unused-parameter "$cc_opt" "$shared" -fPIC -Iinclude \
    $("$php_config" --includes) php-extension/larabind.c "$@" -o "$out/larabind.so"
