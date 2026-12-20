<?php
declare(strict_types=1);

use LaraBind\{Runtime, NativeStream, Value};

require_once __DIR__.'/../../adapters/php/NativeStream.php';

function registerStreamCallbacks(Runtime $runtime, ?Closure $closed = null): void
{
    $runtime->register(220, 'php.iterator.open', [], Value::HANDLE, static function ($scope) use ($runtime) {
        return $runtime->hold($scope, 221, new ArrayIterator(['', "a\0b", 'end']));
    });
    $runtime->register(221, 'php.iterator.pull', [Value::HANDLE], Value::BYTES, static function ($scope, $args) use ($runtime) {
        $iterator = $runtime->resolve($scope, 221, $args[0]);
        if (!$iterator->valid()) {
            return new Value(Value::BYTES, "\0");
        }
        $item = $iterator->current();
        $iterator->next();
        return new Value(Value::BYTES, "\1".$item);
    });
    $runtime->register(222, 'php.iterator.close', [Value::HANDLE], Value::I64, static function ($scope, $args) use ($runtime, $closed) {
        $runtime->release($scope, 221, $args[0]);
        if ($closed) $closed();
        return new Value(Value::I64, 1);
    });
}

function checkStreams(Runtime $runtime): void
{
    $runtime->scope(static function (int $scope) use ($runtime) {
        foreach ([205, 215] as $pull) {
            $iterator = new NativeStream($runtime, 220, $pull, 222);
            same(['', "a\0b", 'end'], iterator_to_array($iterator->items($scope, [], 6, 3)), 'PHP iterator');
        }
        foreach ([[200,201], [200,214], [210,211], [210,204]] as [$open,$pull]) {
            $stream = new NativeStream($runtime, $open, $pull, $open+2);
            $args = [new Value(Value::I64, 65539)];
            $count = static fn () => $runtime->invoke($scope, $open+3)->data;
            same(0, $count(), 'empty reader store');
            $blocks = iterator_to_array($stream->items($scope, $args, 65539, 2));
            same([65536, 3], array_map('strlen', $blocks), 'short final read');
            same(str_repeat("\xab", 65539), implode('', $blocks), 'native bytes');
            same(0, $count(), 'EOF cleanup');
            foreach ($stream->items($scope, $args, 65539, 2) as $block) {
                same(1, $count(), 'live reader');
                break;
            }
            same(0, $count(), 'early exit');
            try {
                iterator_to_array($stream->items($scope, $args, 1, 1));
                throw new LogicException('oversize accepted');
            } catch (LengthException) {}
            same(0, $count(), 'limit cleanup');
            $cancel = false;
            try {
                foreach ($stream->items($scope, $args, 65539, 2, cancelled:
                    static function () use (&$cancel) { return $cancel; }) as $block) {
                    $cancel = true;
                }
                throw new LogicException('cancel ignored');
            } catch (RuntimeException $error) {
                same('Stream cancelled.', $error->getMessage(), 'stream cancellation');
            }
            same(0, $count(), 'cancel cleanup');
            try {
                $stream->items($scope, $args, 65539, 2, deadlineNs: hrtime(true))->rewind();
                throw new LogicException('expired deadline accepted');
            } catch (RuntimeException $error) {
                same('Stream deadline exceeded.', $error->getMessage(), 'expired stream');
            }
            same(0, $count(), 'deadline cleanup');
        }
    });
    if (getenv('LARABIND_STREAM_STRESS') === '1') {
        for ($round = 0; $round < 32; ++$round) {
            $runtime->scope(static function (int $scope) use ($runtime) {
                $readers = [];
                foreach ([200 => 214, 210 => 204] as $open => $pull) {
                    $stream = new NativeStream($runtime, $open, $pull, $open + 2);
                    for ($i = 1; $i <= 32; ++$i) {
                        $args = [new Value(Value::I64, 65536 + $i)];
                        $reader = $stream->items($scope, $args, 65536 + $i, 2);
                        same(65536, strlen($reader->current()), 'first cross-provider block');
                        $readers[$open][$i] = $reader;
                    }
                    same(32, $runtime->invoke($scope, $open+3)->data, 'suspended readers');
                }
                unset($reader);
                for ($i = 32; $i > 0; --$i) {
                    foreach ([210, 200] as $open) {
                        if ($i % 2 === 0) {
                            $readers[$open][$i]->next();
                            same(str_repeat("\xab", $i), $readers[$open][$i]->current(), 'isolated tail');
                            $readers[$open][$i]->next();
                            same(false, $readers[$open][$i]->valid(), 'reader exhausted');
                        }
                        unset($readers[$open][$i]);
                        same($i - 1, $runtime->invoke($scope, $open+3)->data, 'independent cleanup');
                    }
                }
            });
        }
    }
    foreach ([200, 210] as $open) {
        if (getenv('LARABIND_STREAM_STRESS') === '1') {
            $runtime->scope(static function (int $scope) use ($runtime, $open) {
                $reader = new NativeStream($runtime, $open, $open + 1, $open + 2);
                $expected = str_repeat("\xab", 65536);
                $count = 0;
                $baseline = memory_get_usage(true);
                foreach ($reader->items($scope, [new Value(Value::I64, 1 << 30)], 1 << 30, 16384) as $block) {
                    same(true, $expected === $block, 'stress data integrity');
                    ++$count;
                }
                same(16384, $count, '1 GiB native transfer');
                same(true, memory_get_usage(true) - $baseline < 8388608, 'PHP memory growth');
                same(0, $runtime->invoke($scope, $open+3)->data, 'stress release');
            });
        }
        $reader = new NativeStream($runtime, $open, $open+1, $open+2);
        $stale = $runtime->scope(static function (int $scope) use ($reader) {
            $stream = $reader->items($scope, [new Value(Value::I64, 65537)], 65537, 2);
            $stream->rewind();
            return $stream;
        });
        fails(4, 'host', 'ABI_STATUS', static fn () => $stale->next());
        $runtime->scope(static function ($scope) use ($runtime, $open) {
            same(0, $runtime->invoke($scope, $open+3)->data, 'scope reclaimed native reader');
        });
    }
}
