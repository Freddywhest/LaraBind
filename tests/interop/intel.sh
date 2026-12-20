#!/bin/sh
# Run after tools/cross.py for both Intel targets. No downloads or publication.
set -eu
cd "$(dirname "$0")/../.."
(
    cd target/cross/darwin-amd64
    clang -arch x86_64 -std=c11 -Wall -Wextra -Werror -I../../../include \
        ../../../tests/abi/core.c liblarabind_core.dylib -Wl,-rpath,@loader_path -pthread -o core-check
    ./core-check
    clang -arch x86_64 -std=c11 -Wall -Wextra -Werror -I../../../include \
        ../../../tests/abi/providers.c host.dylib -o providers-check
    ./providers-check "$PWD/rust.dylib" "$PWD/go.dylib"
    echo "Intel macOS C host and native providers passed"
)

docker run --rm --pull never --network none --platform linux/amd64 --user www-data \
    -v "$PWD/target/cross/linux-amd64:/artifacts:ro" -v "$PWD/include:/include:ro" \
    -v "$PWD/tests/abi:/work/tests/abi:ro" -v "$PWD/tests/interop:/work/tests/interop:ro" \
    -v "$PWD/adapters/php:/work/adapters/php:ro" -v "$PWD/php-ffi:/work/php-ffi:ro" \
    -v "$PWD/php-extension:/work/php-extension:ro" -e LARABIND_TEST_ARTIFACTS=/artifacts \
    larabind-local:amd64-ffi sh -ec '
        cd /work
        cc -std=c11 -I/include tests/abi/providers.c /artifacts/host.so -o /tmp/providers
        /tmp/providers /artifacts/rust.so /artifacts/go.so
        cc -shared -fPIC -O2 -std=c11 -I/include $(php-config --includes) \
            php-extension/larabind.c /artifacts/host.so -o /tmp/larabind.so
        php -d extension=/tmp/larabind.so tests/interop/check.php extension
        php -d ffi.enable=1 tests/interop/check.php ffi
    '
