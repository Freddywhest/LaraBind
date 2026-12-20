<?php

declare(strict_types=1);

use LaraBind\FfiBackend;

$root = dirname(__DIR__, 2);
require "$root/adapters/php/Runtime.php";
require "$root/php-ffi/FfiBackend.php";

if (!class_exists(\LaraBind\PreloadedHost::class, false)) {
    try {
        FfiBackend::preloaded();
        throw new RuntimeException('Missing preloaded host accepted.');
    } catch (RuntimeException $error) {
        if (!str_contains($error->getMessage(), 'was not preloaded')) {
            throw $error;
        }
    }
}

$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
try {
    FfiBackend::open(
        "$root/target/interop/host.$suffix",
        file_get_contents("$root/target/interop/host.ffi.h"),
    );
} catch (RuntimeException $error) {
    if (!str_contains($error->getMessage(), 'Dynamic FFI is unavailable')) {
        throw $error;
    }
    try {
        FFI::cdef('typedef int policy_probe;');
        throw new RuntimeException('Unrestricted dynamic FFI in preloaded worker.');
    } catch (FFI\Exception $restricted) {
        echo "FFI policy denied loading as requested\n";
        exit(0);
    }
} catch (FFI\Exception $error) {
    if (stripos($error->getMessage(), 'ffi.enable') !== false) {
        echo "FFI policy denied loading as requested\n";
        exit(0);
    }
    throw $error;
}
throw new RuntimeException('FFI loaded despite the disabled policy.');
