<?php

declare(strict_types=1);

use LaraBind\ExtensionBackend;
use LaraBind\Runtime;
use LaraBind\Value;

require __DIR__ . '/../../adapters/php/Runtime.php';
require __DIR__ . '/../../php-extension/ExtensionBackend.php';
require __DIR__ . '/module_layout.php';

// This fixture is restricted to disposable FastCGI test workers.
if (PHP_SAPI !== 'fpm-fcgi' || getenv('LARABIND_BACKEND') !== 'extension') {
    throw new RuntimeException('Use the isolated FPM harness.');
}
$out = dirname(__DIR__, 2) . '/target/interop';
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$runtime = new Runtime(new ExtensionBackend());
foreach (modulePaths($out, $suffix, moduleLayout()) as $library) {
    $runtime->load($library);
}
$runtime->register(2, 'php.bailout', [Value::I64, Value::I64], Value::I64,
    static function (): Value {
        if (getenv('LARABIND_EXIT_PROBE') === '1') {
            exit('PHP exit preserved');
        }
        ini_set('memory_limit', '16M');
        return new Value(Value::BYTES, str_repeat('x', 40 * 1024 * 1024));
    });
$runtime->scope(static function (int $scope) use ($runtime): void {
    foreach ([100, 110] as $new) {
        $runtime->invoke($scope, $new, [new Value(Value::I64, 5)]);
    }
    $runtime->invoke($scope, 13, [new Value(Value::I64, 0), new Value(Value::I64, getmypid())]);
});
echo "unexpected success\n";
