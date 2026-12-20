<?php

declare(strict_types=1);

use LaraBind\Runtime;
use LaraBind\Value;

function checkNativeObjects(Runtime $runtime): void
{
    foreach ([100 => 117, 110 => 107] as $id => $foreignMutate) {
        $startingDrops = 0;
        $stale = $runtime->scope(static function (int $context) use ($runtime, $id, $foreignMutate, &$startingDrops): Value {
            $call = static fn (int $offset, array $args = []): mixed => $runtime->invoke($context, $id + $offset, $args)->data;
            same(0, $call(4), 'owner store starts empty');
            $startingDrops = $call(5);
            $token = $runtime->invoke($context, $id, [new Value(Value::I64, 10)]);
            same(Value::HANDLE, $token->tag, 'native owner token tag');

            same(1, $call(2, [$token]), 'extra retained ownership');
            same(1, $call(3, [$token]), 'release retained reference');
            same(11, $runtime->invoke($context, $foreignMutate, [$token])->data, 'mutation through other native module');
            same(12, $call(1, [$token]), 'owner sees the original object');
            same($startingDrops, $call(5), 'owner did not drop object early');
            fails(9, 'host', 'ABI_STATUS', static fn () => $call(6, [$token]));
            $wrongOwner = $id === 100 ? 111 : 101;
            fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($context, $wrongOwner, [$token]));
            $runtime->scope(static fn (int $other) =>
                fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($other, $id + 1, [$token])));

            same(1, $call(3, [$token]), 'release last reference');
            same(0, $call(4), 'final release removes owner entry');
            same($startingDrops + 1, $call(5), 'native drop runs exactly once');
            fails(9, 'host', 'ABI_STATUS', static fn () => $call(3, [$token]));

            $scoped = $runtime->invoke($context, $id, [new Value(Value::I64, 20)]);
            same(1, $call(2, [$scoped]), 'scope teardown invalidates extra references');
            fails(7, 'host', 'ABI_STATUS', static fn () => $call(8));
            same(2, $call(4), 'scope owns a partially completed call result');
            return $scoped;
        });

        $runtime->scope(static function (int $next) use ($runtime, $id, $startingDrops, $stale): void {
            same(0, $runtime->invoke($next, $id + 4)->data, 'scope exit drains owner store');
            same($startingDrops + 3, $runtime->invoke($next, $id + 5)->data, 'scope and failed-call entries dropped once');
            fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($next, $id + 1, [$stale]));
        });
    }
}
