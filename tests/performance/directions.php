<?php
declare(strict_types=1);

use LaraBind\Runtime;
use LaraBind\Value;

$root = dirname(__DIR__, 2);
require "$root/adapters/php/Runtime.php";
require "$root/php-extension/ExtensionBackend.php";
require "$root/php-ffi/FfiBackend.php";

$out = "$root/target/interop";
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$runtime = new Runtime(match ($argv[1]) {
    'extension' => new LaraBind\ExtensionBackend(),
    'ffi' => LaraBind\FfiBackend::open("$out/host.$suffix", file_get_contents("$out/host.ffi.h")),
});
try {
    foreach (['rust', 'go'] as $role) {
        $runtime->load("$out/$role.$suffix");
    }
    $callbacks = 0;
    $runtime->register(1, 'php.leaf', [Value::I64, Value::I64], Value::I64,
        static function (int $context, array $args) use (&$callbacks): Value {
            ++$callbacks;
            if (getmypid() !== $args[1]->data) {
                throw new LogicException('process changed');
            }
            return new Value(Value::I64, $args[0]->data + 10);
        });
    $runtime->scope(static function (int $context) use ($runtime, &$callbacks) {
        $values = [new Value(Value::I64, 7), new Value(Value::I64, getmypid())];
        $paths = [
            10 => ['php_rust', 107], 20 => ['php_go', 1007],
            11 => ['php_rust_go', 1007], 21 => ['php_go_rust', 107],
            12 => ['php_rust_php', 17], 22 => ['php_go_php', 17],
        ];
        $cpu = static function (): int {
            $usage = getrusage();
            return ($usage['ru_utime.tv_sec'] + $usage['ru_stime.tv_sec']) * 1000000
                + $usage['ru_utime.tv_usec'] + $usage['ru_stime.tv_usec'];
        };
        $results = [];
        foreach ($paths as $id => [$path, $expected]) {
            $times = [];
            for ($i = -50; $i < 1000; ++$i) {
                if ($i === 0) {
                    $callbacks = 0;
                    memory_reset_peak_usage();
                    $before = memory_get_usage();
                    $startCpu = $cpu();
                }
                $start = hrtime(true);
                for ($j = 0; $j < 16; ++$j) {
                    if ($runtime->invoke($context, $id, $values)->data !== $expected) {
                        throw new RuntimeException("unexpected result for $path");
                    }
                }
                if ($i >= 0) {
                    $times[] = (hrtime(true) - $start) / 16;
                }
            }
            $elapsedCpu = $cpu() - $startCpu;
            $peak = memory_get_peak_usage() - $before;
            if ($callbacks !== (in_array($id, [12, 22], true) ? 16000 : 0)) {
                throw new RuntimeException('unexpected callback count');
            }
            sort($times);
            $results[$path] = [
                'p50_ns' => $times[499], 'p95_ns' => $times[949], 'p99_ns' => $times[989],
                'calls_per_second' => (int)(1e12 / array_sum($times)),
                'callbacks' => $callbacks, 'process_cpu_us' => $elapsedCpu,
                'php_peak_delta_bytes' => $peak, 'samples_ns' => $times,
            ];
        }
        echo json_encode($results, JSON_THROW_ON_ERROR), PHP_EOL;
    });
} finally {
    $runtime->close();
}
