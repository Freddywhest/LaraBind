#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
export LARABIND_PROFILE=release

uname -sm
getconf GNU_LIBC_VERSION
cc --version | sed -n '1p'
rustc -vV
go version
php --version
phpize --version
php-fpm --version
php -r 'printf("ZTS=%d ffi=%d ffi.enable=%s\n", PHP_ZTS, extension_loaded("ffi"), ini_get("ffi.enable"));'
if ! php -n -r 'exit(extension_loaded("ffi") ? 0 : 1);'; then
    export LARABIND_FPM_FFI_EXTENSION=ffi.so
fi

sh tests/interop/build.sh
sh tests/abi/run.sh
php -d ffi.enable=false tests/interop/ffi_disabled.php
php -d ffi.enable=false -d extension="$PWD/target/interop/larabind.so" tests/interop/check.php extension
python3 tests/interop/packaging.py
for image in target/release/liblarabind_core.so target/interop/host.so target/interop/larabind.so \
    target/interop/packaging/*/*.so; do
    printf '\n%s\n' "$image"
    header=$(LC_ALL=C readelf -h "$image")
    case "$(uname -m)" in
        aarch64) machine=AArch64 ;;
        x86_64) machine="Advanced Micro Devices X86-64" ;;
        *) printf '%s\n' 'Unrecognized Phase 1 ELF architecture.' >&2; exit 1 ;;
    esac
    printf '%s\n' "$header" | awk -v machine="$machine" '
        /Class:.*ELF64/ {class_ok=1}
        /Type:.*DYN/ {type_ok=1}
        /Machine:/ && index($0, machine) {machine_ok=1}
        /Class:|Type:|Machine:/ {print}
        END {if (!(class_ok && type_ok && machine_ok)) exit 1}
    '
    entries=$(LC_ALL=C readelf -d "$image")
    printf '%s\n' "$entries" | awk '
        /NEEDED|RPATH|RUNPATH/ {print}
        /NEEDED|RPATH|RUNPATH/ && index($0, "[/") {absolute=1}
        END {if (absolute) exit 1}
    '
done
for layout in aggregate split; do
    for backend in extension ffi; do
        printf '\nLinux FPM: %s %s\n' "$layout" "$backend"
        LARABIND_LAYOUT="$layout" python3 tests/interop/fpm.py --backend "$backend"
    done
done

python3 tests/interop/relocation.py
