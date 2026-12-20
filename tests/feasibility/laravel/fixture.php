<?php

declare(strict_types=1);

use LaraBind\ExtensionBackend;
use LaraBind\FfiBackend;
use LaraBind\Runtime;

function fixtureRuntime(string $backend): Runtime
{
    $root = dirname(__DIR__, 3);
    require_once "$root/adapters/php/Runtime.php";
    $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
    if ($backend === 'extension') {
        require_once "$root/php-extension/ExtensionBackend.php";
        return new Runtime(new ExtensionBackend());
    }
    if ($backend !== 'ffi') {
        throw new InvalidArgumentException('Select extension or ffi.');
    }
    require_once "$root/php-ffi/FfiBackend.php";
    return new Runtime(FfiBackend::open(
        "$root/target/interop/host.$suffix",
        file_get_contents("$root/target/interop/host.ffi.h"),
    ));
}

function equals(mixed $expected, mixed $actual, string $message): void
{
    if ($expected !== $actual) {
        throw new RuntimeException($message . ': ' . var_export($actual, true));
    }
}
