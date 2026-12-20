<?php
declare(strict_types=1);

use LaraBind\ChunkPump;
use LaraBind\Laravel\Native;

$app = require __DIR__.'/app.php';
app(Native::class)->scope(function ($api) {
    $input = hash_init('sha256');
    $output = hash_init('sha256');
    $written = 0;
    $closed = false;
    $source = static function () use ($input, &$written, &$closed): Generator {
        try {
            for ($index = 0; $index < 16384; ++$index) {
                check($written === 65536 * $index, 'producer read ahead');
                $block = str_repeat(pack('V', $index), 16384);
                hash_update($input, $block);
                yield $block;
            }
        } finally {
            $closed = true;
        }
    };
    $transform = fn ($bytes) => $api->go_larabind_local_application_app_Block($api->rust_app_block($bytes));
    $write = static function ($bytes) use ($output, &$written) {
        $count = min(32000, strlen($bytes));
        if ($written % 16777216 === 0) {
            usleep(1000);
        }
        hash_update($output, substr($bytes, 0, $count));
        $written += $count;
        return $count;
    };
    $baseline = memory_get_usage(true);
    $total = ChunkPump::run($source, 1 << 30, $transform, $write);
    check($total === 1 << 30 && $closed, 'size and cleanup');
    $digest = hash_final($output);
    check($digest === hash_final($input), 'integrity');
    check(memory_get_usage(true) - $baseline < 8388608, 'retained PHP memory');
    check(ChunkPump::run(fn () => [], 0, $transform, $write) === 0, 'empty input');
    try {
        ChunkPump::run(fn () => throw new LogicException('expired source started'), 1, $transform, $write,
            deadlineNs: hrtime(true));
        throw new LogicException('expired deadline accepted');
    } catch (RuntimeException $error) {
        check($error->getMessage() === 'Stream deadline exceeded.', 'deadline error');
    }
    $pulls = 0;
    $disconnected = false;
    $released = false;
    try {
        ChunkPump::run(static function () use (&$pulls, &$released) {
            try {
                ++$pulls;
                yield 'block';
                ++$pulls;
                yield 'extra';
            } finally {
                $released = true;
            }
        }, 10, $transform, static function ($data) use (&$disconnected) {
            $disconnected = true;
            return strlen($data);
        }, static function () use (&$disconnected) { return $disconnected; });
        throw new LogicException('disconnect ignored');
    } catch (RuntimeException $error) {
        check($error->getMessage() === 'Stream cancelled.' && $released && $pulls === 1, 'disconnect cleanup');
    }
    foreach (['cancel', 'writer', 'reader'] as $case) {
        $closed = false;
        $failed = static function () use (&$closed): Generator {
            try {
                yield "x\0";
                throw new RuntimeException('reader');
            } finally {
                $closed = true;
            }
        };
        try {
            ChunkPump::run($failed, 2, $transform, fn ($bytes) => $case === 'writer' ? 0 : strlen($bytes),
                static function () use ($case) { static $checks = 0; return $case === 'cancel' && ++$checks > 1; });
            throw new LogicException('Expected failure');
        } catch (RuntimeException $error) {
            check($closed, 'cleanup after failure');
            check($error->getMessage() === match ($case) {
                'writer' => 'Invalid stream write count.', 'reader' => 'reader', 'cancel' => 'Stream cancelled.',
            }, 'unexpected stream error');
        }
    }
    echo "Stream passed $total $digest\n";
});
$app->terminate();
