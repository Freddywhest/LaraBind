<?php

declare(strict_types=1);

if ($argc !== 2) {
    throw new InvalidArgumentException('Pass the path to the Go shared library.');
}

$ffi = FFI::cdef(<<<'C'
typedef int64_t (*php_callback)(int64_t value, int64_t pid);
int64_t probe_round_trip(int64_t value, php_callback callback);
C, $argv[1]);

$observed = [];
for ($i = 0; $i < 100; ++$i) {
    $result = $ffi->probe_round_trip(
        $i,
        static function (int $value, int $pid) use (&$observed): int {
            $observed[] = [$value, $pid];
            return $value * 2;
        },
    );

    if ($result !== ($i + 1) * 2 || $observed[$i] !== [$i + 1, getmypid()]) {
        throw new RuntimeException("Unexpected value or PID at iteration $i.");
    }
}
if (count($observed) !== 100) {
    throw new RuntimeException('Expected exactly 100 synchronous callbacks.');
}

echo "100 PHP → Go → PHP round trips passed in PID ", getmypid(), PHP_EOL;
