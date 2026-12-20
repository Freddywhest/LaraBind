#!/bin/sh
set -eu

cd "$(dirname "$0")/../.."
c_compiler=${CC:-cc}
cpp_compiler=${CXX:-c++}
cargo=${CARGO:-cargo}
profile=${LARABIND_PROFILE:-debug}
case "$profile" in
    debug) cargo_profile= ;;
    release) cargo_profile=--release ;;
    *) printf '%s\n' 'LARABIND_PROFILE must be debug or release.' >&2; exit 1 ;;
esac
target_dir=${CARGO_TARGET_DIR:-target}
case "$target_dir" in
    /*) ;;
    *) target_dir="$PWD/$target_dir" ;;
esac

"$c_compiler" -std=c11 -pedantic -Wall -Wextra -Werror -Iinclude -fsyntax-only tests/abi/header.c
"$cpp_compiler" -x c++ -std=c++11 -pedantic -Wall -Wextra -Werror -Iinclude -fsyntax-only tests/abi/header.c
CARGO_TARGET_DIR="$target_dir" "$cargo" build --locked --offline ${cargo_profile:+$cargo_profile}

case "$(uname -s)" in
    Darwin) core_lib="$target_dir/$profile/liblarabind_core.dylib" ;;
    Linux) core_lib="$target_dir/$profile/liblarabind_core.so" ;;
    *) printf '%s\n' 'ABI runtime fixture currently targets macOS and Linux.' >&2; exit 1 ;;
esac

"$c_compiler" -std=c11 -pedantic -Wall -Wextra -Werror -Iinclude tests/abi/core.c "$core_lib" -pthread \
    -Wl,-rpath,"$target_dir/$profile" -o "$target_dir/$profile/larabind-abi-fixture"
"$target_dir/$profile/larabind-abi-fixture"
printf '%s\n' 'C/C++ header checks and C-to-Rust ABI fixture passed.'

fixture_dir="$target_dir/$profile"
"$c_compiler" -std=c11 -Wall -Wextra -Werror -Iinclude \
    -c tests/abi/measured_host.c -o "$fixture_dir/larabind-host-fixture.o"
"$c_compiler" -std=c11 -Wall -Wextra -Werror -Iinclude tests/abi/allocator.c \
    "$fixture_dir/larabind-host-fixture.o" "$core_lib" -pthread -ldl \
    -Wl,-rpath,"$fixture_dir" -o "$fixture_dir/larabind-allocator-fixture"
"$fixture_dir/larabind-allocator-fixture"
printf '%s\n' 'Host allocation faults recovered and tracked allocations returned to zero.'
