<?php
declare(strict_types=1);

use LaraBind\{ExtensionBackend, FfiBackend, NativeStream, Runtime, Value};

if (PHP_SAPI !== 'fpm-fcgi') {
    throw new RuntimeException('Use only the disposable FPM harness.');
}
$root = dirname(__DIR__, 2);
require "$root/adapters/php/Runtime.php";
require "$root/adapters/php/NativeStream.php";
require "$root/php-extension/ExtensionBackend.php";
require "$root/php-ffi/FfiBackend.php";
require __DIR__.'/module_layout.php';

$out = "$root/target/interop";
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$runtime = new Runtime(extension_loaded('larabind') ? new ExtensionBackend()
    : (getenv('LARABIND_BACKEND') === 'preloaded'
        ? FfiBackend::preloaded()
        : FfiBackend::open("$out/host.$suffix", file_get_contents("$out/host.ffi.h"))));
$previous = ignore_user_abort(true);
try {
    foreach (modulePaths($out, $suffix, moduleLayout()) as $path) {
        $runtime->load($path);
    }
    $open = getenv('LARABIND_READER') === 'rust' ? 200 : 210;
    $runtime->scope(static function ($scope) use ($runtime, $open) {
        $stream = new NativeStream($runtime, $open, $open+1, $open+2);
        try {
            foreach ($stream->items($scope, [new Value(Value::I64, 1 << 27)], 1 << 27, 2048,
                hrtime(true) + 5_000_000_000, static fn () => connection_aborted() !== 0) as $chunk) {
                echo $chunk;
                flush();
            }
            throw new LogicException('Disconnect not observed.');
        } catch (RuntimeException $error) {
            if ($error->getMessage() !== 'Stream cancelled.' || !connection_aborted()
                || $runtime->invoke($scope, $open+3)->data !== 0) {
                throw $error;
            }
        }
    });
} finally {
    $runtime->close();
    ignore_user_abort((bool)$previous);
}
error_log('LaraBind disconnected and released '.getmypid().' '.$open);
