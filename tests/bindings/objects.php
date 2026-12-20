<?php
declare(strict_types=1);

use LaraBind\Runtime;
use LaraBind\ExtensionBackend;
use LaraBind\FfiBackend;
use Rust\Objects\CounterObject as RustCounter;
use Go\Objects\CounterObject as GoCounter;

$root = dirname(__DIR__, 2);
require "$root/adapters/php/Runtime.php";
require "$root/php-extension/ExtensionBackend.php";
require "$root/php-ffi/FfiBackend.php";
require $argv[1].'/php/Rust/Objects/CounterObject.php';
require $argv[1].'/php/Go/Objects/CounterObject.php';
$out = "$root/target/interop";
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$runtime = new Runtime(extension_loaded('larabind') ? new ExtensionBackend()
    : FfiBackend::open("$out/host.$suffix", file_get_contents("$out/host.ffi.h")));
function verify(bool $condition): void {
    if (!$condition) throw new RuntimeException('Native object test failed');
}
try {
    foreach (['rust', 'go'] as $language) $runtime->load("$out/$language.$suffix");
    foreach ([RustCounter::class => 100, GoCounter::class => 110] as $class => $id) {
        $count = fn ($offset) => $runtime->scope(fn ($scope) => $runtime->invoke($scope, $id + $offset)->data);
        $start = $count(5);
        for ($i = 0; $i < 100; ++$i) {
            $escaped = $class::with($i, static function ($counter) use ($i) {
                verify($counter->increment() === $i + 1);
                verify($counter->incrementThroughPeer() === $i + 2);
                try { serialize($counter); throw new RuntimeException('serialization accepted'); }
                catch (LogicException) {}
                try { clone $counter; throw new RuntimeException('clone accepted'); }
                catch (Error) {}
                return $counter;
            }, $runtime);
            try { $escaped->increment(); throw new RuntimeException('stale reference accepted'); }
            catch (LogicException) {}
        }
        try {
            $class::with(0, fn ($object) => throw new DomainException('abort'), $runtime);
            throw new RuntimeException('lost exception');
        } catch (DomainException) {}
        verify($count(4) === 0 && $count(5) === $start + 101);
    }
} finally {
    $runtime->close();
}
echo "Typed object identity, cross-provider mutation and 202 drops passed\n";
