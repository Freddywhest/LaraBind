<?php

declare(strict_types=1);

use LaraBind\Value;

require __DIR__ . '/fixture.php';

$backend = $argv[1] ?? '';
$mode = $argv[2] ?? '';
$selected = match ($mode) {
    'rust' => ['rust' => 50],
    'go' => ['go' => 60],
    'both' => ['rust' => 50, 'go' => 60],
    default => throw new InvalidArgumentException('Select rust, go, or both.'),
};
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$out = dirname(__DIR__, 3) . '/target/laravel';
$runtime = fixtureRuntime($backend);
try {
    foreach ($selected as $language => $id) {
        $runtime->load("$out/$language-framework.$suffix");
    }
    $runtime->scope(static function (int $context) use ($runtime, $selected): void {
        foreach ($selected as $language => $id) {
            foreach (['LaraBind Café' => 'larabind-café', '' => ''] as $input => $expected) {
                $result = $runtime->invoke($context, $id, [
                    new Value(Value::TEXT, $input),
                    new Value(Value::I64, getmypid()),
                ]);
                equals(Value::TEXT, $result->tag, "$language response tag");
                equals($expected, $result->data, "$language official slug API");
            }
        }
    });
    echo "$backend $mode official Laravel slug fixture passed in PHP PID ", getmypid(), "\n";
} finally {
    $runtime->close();
}
