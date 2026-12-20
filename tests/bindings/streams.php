<?php
declare(strict_types=1);

use LaraBind\{Runtime, Value, NativeFailure, NativeStream, ExtensionBackend, FfiBackend, Generated\Streams};
$root = dirname(__DIR__, 2);
require "$root/adapters/php/Runtime.php";
require "$root/php-extension/ExtensionBackend.php";
require "$root/php-ffi/FfiBackend.php";
require "$root/tests/interop/streams.php";
require $argv[1];
$out = "$root/target/interop";
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$runtime = new Runtime(extension_loaded('larabind') ? new ExtensionBackend()
    : FfiBackend::open("$out/host.$suffix", file_get_contents("$out/host.ffi.h")));

function verify(bool $ok): void {
    if (!$ok) throw new LogicException('Stream check failed');
}

try {
    foreach (['rust', 'go'] as $language) $runtime->load("$out/$language.$suffix");
    registerStreamCallbacks($runtime);
    $opens = $closes = 0;
    $runtime->register(310, 'test.open', [], Value::HANDLE, static function ($scope) use ($runtime, &$opens) {
        ++$opens;
        return $runtime->hold($scope, 221, new ArrayIterator(['one']));
    });
    $runtime->register(311, 'test.wrong', [Value::HANDLE], Value::TEXT,
        static fn () => new Value(Value::TEXT, 'wrong'));
    $runtime->register(312, 'test.close', [Value::HANDLE], Value::I64,
        static function ($scope, $args) use ($runtime, &$closes) {
            ++$closes;
            $runtime->release($scope, 221, $args[0]);
            throw new LogicException('close failed');
        });
    $runtime->scope(static function ($scope) use ($runtime, &$opens, &$closes) {
        foreach ([[310,311,222], [310,221,220], [311,221,222],
                  [310,203,222], [310,211,213], [310,999999,222], [200,201,202]] as $ids) {
            try {
                iterator_to_array((new NativeStream($runtime, ...$ids))->items($scope, [], 3, 1));
                throw new LogicException('Bad signature accepted');
            } catch (UnexpectedValueException) {}
        }
        verify($opens === 0);
        $broken = new NativeStream($runtime, 310, 221, 312);
        try {
            iterator_to_array($broken->items($scope, [], 2, 1));
            throw new LogicException('Limit lost');
        } catch (LengthException) {}
        try {
            iterator_to_array($broken->items($scope, [], 3, 1));
            throw new LogicException('Close error lost');
        } catch (NativeFailure) {}
        verify($opens === 2 && $closes === 2);
        $api = new Streams($runtime, $scope);
        foreach (['rustBlocks'=>203, 'goBlocks'=>213, 'rustViaGo'=>203, 'goViaRust'=>213] as $name=>$count) {
            $reader = $api->$name(65539, 65539, 2);
            verify($runtime->invoke($scope, $count)->data === 0);
            verify(iterator_to_array($reader) === [str_repeat("\xab", 65536), str_repeat("\xab", 3)]);
            try {
                iterator_to_array($api->$name(5, 4, 1));
                throw new LogicException('Limit accepted');
            } catch (LengthException) {}
            verify($runtime->invoke($scope, $count)->data === 0);
        }
        foreach (['iteratorViaRust','iteratorViaGo'] as $name) {
            verify(iterator_to_array($api->$name(6, 3)) === ['', "a\0b", 'end']);
        }
    });
} finally {
    $runtime->close();
}


// An older FFI declaration has no preflight API. Keep PHP registration
// checks and exercise the original host dispatch path for native readers.
if (!extension_loaded('larabind')) {
    $legacy = preg_replace('/^pb_status pb_(?:host_)?check_signature.*$/m', '', file_get_contents("$out/host.ffi.h"));
    $backend = FfiBackend::open("$out/host.$suffix", $legacy);
    verify($backend->acceptsSignature(200, chr(Value::I64), Value::HANDLE) === null);
    $runtime = new Runtime($backend);
    try {
        $runtime->load("$out/rust.$suffix");
        registerStreamCallbacks($runtime);
        $runtime->scope(static function (int $scope) use ($runtime) {
            $reader = new Streams($runtime, $scope);
            verify(iterator_to_array($reader->rustBlocks(2, 2, 1)) === ["\xab\xab"]);
            try {
                iterator_to_array((new NativeStream($runtime, 220, 221, 220))->items($scope, [], 6, 3));
                throw new LogicException('Older FFI skipped PHP signature checks');
            } catch (UnexpectedValueException) {}
        });
    } finally {
        $runtime->close();
    }
}
echo "Generated streams passed\n";
