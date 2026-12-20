<?php

declare(strict_types=1);

use Illuminate\Database\Capsule\Manager;
use Illuminate\Database\Connection;
use Illuminate\Database\Schema\Blueprint;
use LaraBind\Laravel\SharedTransaction;
use LaraBind\NativeFailure;
use LaraBind\Value;

require __DIR__ . '/vendor/autoload.php';
require dirname(__DIR__) . '/fixture.php';
require dirname(__DIR__, 4) . '/integrations/laravel/SharedTransaction.php';

function expectFailure(string $code, Closure $operation): void
{
    try {
        $operation();
    } catch (NativeFailure $error) {
        equals($code, $error->nativeCode, 'transaction failure');
        return;
    }
    throw new RuntimeException("Expected transaction failure $code");
}

$path = tempnam(sys_get_temp_dir(), 'larabind-tx-');
if ($path === false) {
    throw new RuntimeException('Unable to create a temporary SQLite database.');
}
$backend = $argv[1] ?? '';
try {
    $capsule = new Manager();
    $configuration = ['driver' => 'sqlite', 'database' => $path, 'prefix' => ''];
    $capsule->addConnection($configuration);
    $capsule->addConnection($configuration, 'independent');
    $owner = $capsule->getConnection();
    $independent = $capsule->getConnection('independent');
    $observer = new PDO("sqlite:$path");
    $owner->getSchemaBuilder()->create('entries', static function (Blueprint $table): void {
        $table->increments('id');
        $table->string('value');
    });
    $read = static fn (): array => $observer->query('select value from entries order by id')->fetchAll(PDO::FETCH_COLUMN);
    $write = static fn (Connection $connection, string $value): bool =>
        $connection->table('entries')->insert(['value' => $value]);

    $runtime = fixtureRuntime($backend);
    try {
        $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
        $out = dirname(__DIR__, 4) . '/target/interop';
        $runtime->load("$out/rust.$suffix");
        $runtime->load("$out/go.$suffix");
        $transactions = new SharedTransaction($runtime);
        $attempts = 0;
        foreach ([77 => $owner, 78 => $independent] as $id => $connection) {
            $runtime->register($id, "php.tx.$id", [Value::HANDLE, Value::TEXT], Value::BOOL,
                static function (int $context, array $args) use ($transactions, $connection, $owner, $write, &$attempts): Value {
                    $inserted = $transactions->execute($context, $args[0], $connection,
                        static function (Connection $live) use ($owner, $args, $write, &$attempts): bool {
                            equals($owner->getPdo(), $live->getPdo(), 'physical connection identity');
                            ++$attempts;
                            return $write($live, $args[1]->data);
                        });
                    return new Value(Value::BOOL, $inserted);
                });
        }
        $nativeWrite = static function (int $context, int $export, Value $token, string $label) use ($runtime): void {
            equals(true, $runtime->invoke($context, $export, [$token, new Value(Value::TEXT, $label)])->data,
                "write $label");
        };

        $runtime->scope(static function (int $context) use (
            $transactions, $owner, $runtime, $write, $nativeWrite, $read, &$attempts,
        ): void {
            $committed = ['php', 'rust', 'go'];
            $closed = $transactions->run($context, $owner, static function (Value $token) use (
                $context, $owner, $write, $nativeWrite, $read,
            ): Value {
                $write($owner, 'php');
                $nativeWrite($context, 17, $token, 'rust');
                $nativeWrite($context, 27, $token, 'go');
                equals([], $read(), 'independent reader cannot see uncommitted rows');
                return $token;
            });
            equals($committed, $read(), 'commit across all three languages');
            expectFailure('ABI_STATUS', static fn () => $nativeWrite($context, 17, $closed, 'stale'));

            expectFailure('PANIC', static fn () => $transactions->run($context, $owner,
                static function (Value $token) use ($context, $owner, $runtime, $write, $nativeWrite): void {
                    $write($owner, 'rollback-php');
                    $nativeWrite($context, 17, $token, 'rollback-rust');
                    $nativeWrite($context, 27, $token, 'rollback-go');
                    $runtime->invoke($context, 25);
                }));
            equals($committed, $read(), 'rollback after native failure');

            // Keep an extra reference on purpose. A retained object token
            // cannot reactivate the expired database capability.
            $type = (new ReflectionClass(SharedTransaction::class))->getConstant('TYPE');
            $retained = $transactions->run($context, $owner, static function (Value $token) use (
                $runtime, $context, $type,
            ): Value {
                $runtime->retain($context, $type, $token);
                return $token;
            });
            try {
                expectFailure('TRANSACTION_CONNECTION', static fn () => $transactions->run($context, $owner,
                    static fn () => $nativeWrite($context, 27, $retained, 'expired')));
            } finally {
                $runtime->release($context, $type, $retained);
            }
            equals($committed, $read(), 'expired retained capability did not write');

            $before = $attempts;
            expectFailure('TRANSACTION_CONNECTION', static fn () => $transactions->run($context, $owner,
                static fn (Value $token) => $nativeWrite($context, 18, $token, 'independent')));
            equals($before, $attempts, 'separate-connection operation was rejected before write');
            equals($committed, $read(), 'separate connection did not alter persisted rows');

            $transactions->run($context, $owner, static function (Value $outer) use (
                $transactions, $runtime, $context, $owner, $nativeWrite,
            ): void {
                $nativeWrite($context, 17, $outer, 'outer-rust');
                expectFailure('PANIC', static fn () => $transactions->run($context, $owner,
                    static function (Value $inner) use ($context, $runtime, $nativeWrite): void {
                        $nativeWrite($context, 27, $inner, 'inner-go');
                        $runtime->invoke($context, 25);
                    }));
                $nativeWrite($context, 27, $outer, 'outer-go');
            });
            equals([...$committed, 'outer-rust', 'outer-go'], $read(), 'savepoint rollback preserves outer work');
        });
        echo "$backend Illuminate SQLite commit, rollback, savepoint, and connection guards passed\n";
    } finally {
        $runtime->close();
    }
} finally {
    unset($observer);
    unlink($path);
}
