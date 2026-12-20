<?php

declare(strict_types=1);

use LaraBind\ExtensionBackend;
use LaraBind\FfiBackend;
use LaraBind\NativeFailure;
use LaraBind\Runtime;
use LaraBind\Value;

require __DIR__ . '/../../adapters/php/Runtime.php';
require __DIR__ . '/native_objects.php';
require __DIR__ . '/streams.php';
require __DIR__ . '/module_layout.php';

function same(mixed $expected, mixed $actual, string $label): void
{
    if ($expected !== $actual) {
        throw new RuntimeException("$label mismatch");
    }
}

function fails(int $status, string $origin, string $code, Closure $probe): void
{
    try {
        $probe();
    } catch (NativeFailure $error) {
        $type = match ($status) {
            1 => \LaraBind\ArgumentFailure::class,
            4 => \LaraBind\ContextFailure::class,
            6 => \LaraBind\RegistrationFailure::class,
            7 => match ($code) {
                'CALLBACK_EXCEPTION' => \LaraBind\CallbackFailure::class,
                'PANIC' => \LaraBind\PanicFailure::class,
                default => \LaraBind\ExecutionFailure::class,
            },
            9 => \LaraBind\HandleFailure::class,
            default => NativeFailure::class,
        };
        same(true, $error instanceof $type, 'typed ABI failure');
        same($status, $error->status, 'status');
        same($origin, $error->language, 'language');
        same($code, $error->nativeCode, 'code');
        return;
    }
    throw new RuntimeException('Expected failure');
}

$backend = $argv[1] ?? getenv('LARABIND_BACKEND');
$out = getenv('LARABIND_TEST_ARTIFACTS') ?: dirname(__DIR__, 2) . '/target/interop';
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
if ($backend === 'ffi' || $backend === 'preloaded') {
    require __DIR__ . '/../../php-ffi/FfiBackend.php';
    $runtime = new Runtime($backend === 'preloaded' ? FfiBackend::preloaded() : FfiBackend::open("$out/host.$suffix", file_get_contents("$out/host.ffi.h")), [LogicException::class => "RULE_FAILED"]);
} elseif ($backend === 'extension') {
    require __DIR__ . '/../../php-extension/ExtensionBackend.php';
    $runtime = new Runtime(new ExtensionBackend(), [LogicException::class => "RULE_FAILED"]);
} else {
    throw new RuntimeException('Select ffi or extension.');
}

try {
    foreach ([[stdClass::class => 'BAD'], [LogicException::class => 'private detail'],
        [LogicException::class => str_repeat('A', 49)]] as $invalid) {
        try {
            new \LaraBind\DispatchTrace($invalid);
            throw new LogicException('Unsafe cause code accepted');
        } catch (InvalidArgumentException) {}
    }
    $layout = moduleLayout();
    $libraries = modulePaths($out, $suffix, $layout);
    $started = hrtime(true);
    foreach ($libraries as $library) {
        $runtime->load($library);
    }
    $loadNs = hrtime(true) - $started;
    $extended = $layout !== 'base';
    if ($extended) {
        fails(6, 'host', 'ABI_STATUS', static fn () => $runtime->load($libraries[array_key_last($libraries)]));
    }
    $runtime->register(1, 'php.leaf', [Value::I64, Value::I64], Value::I64,
        static function (int $context, array $args): Value {
            same(getmypid(), $args[1]->data, 'PHP process identity');
            return new Value(Value::I64, $args[0]->data + 10);
        });
    $runtime->register(2, 'php.failure', [Value::I64, Value::I64], Value::I64,
        static fn () => throw new LogicException('fixture exception', 0, new RuntimeException('private detail')));

    $runtime->register(3, 'php.text', [Value::TEXT], Value::TEXT,
        static fn (int $context, array $args): Value => $args[0]);
    $runtime->register(4, 'php.null', [Value::NIL], Value::NIL,
        static fn (int $context, array $args): Value => $args[0]);
    $runtime->register(5, 'php.bool', [Value::BOOL], Value::BOOL,
        static fn (int $context, array $args): Value => $args[0]);
    $runtime->register(6, 'php.float', [Value::F64], Value::F64,
        static fn (int $context, array $args): Value => $args[0]);

    $runtime->register(7, 'php.object', [Value::HANDLE], Value::HANDLE,
        static function (int $context, array $args) use ($runtime): Value {
            $runtime->resolve($context, 99, $args[0])->count++;
            return $args[0];
        });
    $runtime->register(8, 'php.forget', [Value::HANDLE], Value::HANDLE,
        static function (int $context, array $args) use ($runtime): Value {
            $runtime->release($context, 99, $args[0]);
            return $args[0];
        });
    $runtime->register(9, 'php.reenter', [Value::I64, Value::I64], Value::I64,
        static fn (int $scope, array $args) => $runtime->invoke($scope, 13, $args));
    registerStreamCallbacks($runtime);
    $pid = getmypid();
    $values = [new Value(Value::I64, 7), new Value(Value::I64, $pid)];
    $priorContext = getenv('LARABIND_PRIOR_CONTEXT');
    if ($priorContext !== false && (int)getenv('LARABIND_PRIOR_PID') === $pid) {
        fails(4, 'host', 'ABI_STATUS', static fn () => $runtime->invoke((int)$priorContext, 10, $values));
    }
    $scopeWeak = null;
    $scopeToken = null;
    $context = $runtime->scope(static function (int $context) use ($runtime, $values, $extended, &$scopeWeak, &$scopeToken): int {
        $directions = [
            10 => [107, 'PHP → Rust'],
            20 => [1007, 'PHP → Go'],
            11 => [1007, 'Rust → Go'],
            21 => [107, 'Go → Rust'],
            12 => [17, 'Rust → PHP'],
            22 => [17, 'Go → PHP'],
        ];
        foreach ($directions as $id => [$expected, $name]) {
            same($expected, $runtime->invoke($context, $id, $values)->data, $name);
        }
        if ($extended) {
            foreach ([30 => 307, 31 => 307, 40 => 407, 41 => 307] as $id => $expected) {
                same($expected, $runtime->invoke($context, $id, $values)->data, 'equivalent module dispatch');
            }
        }
        foreach ([14, 24] as $id) {
            foreach (["\x00\xffa", ''] as $bytes) {
                same($bytes, $runtime->invoke($context, $id, [new Value(Value::BYTES, $bytes)])->data, 'binary');
            }
        }
        foreach ([3 => [Value::TEXT, 'café'], 4 => [Value::NIL, null],
            5 => [Value::BOOL, true], 6 => [Value::F64, 1.25]] as $id => [$tag, $value]) {
            same($value, $runtime->invoke($context, $id, [new Value($tag, $value)])->data, 'scalar');
        }
        fails(1, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($context, 3, [new Value(Value::TEXT, "\xff")]));
        $previous = null;
        foreach ([9, 23] as $entry) {
            try {
                $runtime->invoke($context, $entry, $values);
                throw new LogicException('Expected traced callback failure');
            } catch (NativeFailure $error) {
                same(true, strlen($error->traceId) === 32 && $previous !== $error->traceId, 'isolated trace');
                $previous = $error->traceId;
                same($entry === 9 ? [['export'=>9], ['callback'=>9], ['export'=>13], ['callback'=>2]]
                    : [['export'=>23], ['callback'=>2]], $error->frames, 'trace frames');
                same($entry === 9 ? [9, 13, 23, 2] : [23, 2], $error->dispatchPath, 'native dispatch IDs');
                same(['RULE_FAILED', 'runtime'], $error->causes, 'safe cause chain');
                same(false, str_contains(json_encode($error), 'private detail'), 'cause redaction');
            }
        }
        fails(7, 'php', 'CALLBACK_EXCEPTION', static fn () => $runtime->invoke($context, 13, $values));
        fails(7, 'php', 'CALLBACK_EXCEPTION', static fn () => $runtime->invoke($context, 23, $values));
        if (PHP_SAPI === 'cli') {
            fails(7, 'rust', 'PANIC', static fn () => $runtime->invoke($context, 15));
            fails(7, 'go', 'PANIC', static fn () => $runtime->invoke($context, 25));
        }
        fails(1, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($context, 10, [new Value(Value::BYTES, '7'), $values[1]]));
        same(107, $runtime->invoke($context, 10, $values)->data, 'recovery');

        $object = (object)['count' => 0];
        $weak = WeakReference::create($object);
        $handle = $runtime->hold($context, 99, $object);
        same($object, $runtime->resolve($context, 99, $handle), 'object identity');
        unset($object);
        $runtime->retain($context, 99, $handle);
        $runtime->release($context, 99, $handle);
        fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->resolve($context, 100, $handle));
        $runtime->scope(static fn (int $other) =>
            fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($other, 16, [$handle])));
        $returned = $runtime->invoke($context, 16, [$handle]); // PHP → Rust → Go → PHP.
        same($handle->data, $returned->data, 'returned handle identity');
        same(1, $weak->get()->count, 'mutation of the original object');
        $runtime->release($context, 99, $returned);
        same(null, $weak->get(), 'final release drops owner storage');
        fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->release($context, 99, $handle));
        fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($context, 16, [$handle]));
        $lost = $runtime->hold($context, 99, (object)['count' => 0]);
        fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($context, 8, [$lost]));
        $scoped = new stdClass();
        $scopeWeak = WeakReference::create($scoped);
        $scopeToken = $runtime->hold($context, 99, $scoped);
        $runtime->retain($context, 99, $scopeToken);
        return $context;
    });
    fails(4, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($context, 10, $values));
    same(null, $scopeWeak->get(), 'scope exit drops all remaining owner references');
    $runtime->scope(static fn (int $next) =>
        fails(9, 'host', 'ABI_STATUS', static fn () => $runtime->invoke($next, 16, [$scopeToken])));
    checkNativeObjects($runtime);
    checkStreams($runtime);
    if (getenv('LARABIND_MEASURE') === '1') {
        $rss = getrusage()['ru_maxrss'] * (PHP_OS_FAMILY === 'Darwin' ? 1 : 1024);
        echo 'packaging ', json_encode(['layout' => $layout, 'load_ns' => $loadNs, 'rss_bytes' => $rss],
            JSON_THROW_ON_ERROR), PHP_EOL;
    }
    echo "$backend: six directions, same PID $pid, context $context, scalar and binary, nested errors and stale scope passed\n";
} finally {
    $runtime->close();
}
