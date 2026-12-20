<?php

declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Database\Connection;
use PDO;
use LaraBind\NativeFailure;
use LaraBind\Runtime;
use LaraBind\Value;

/** PHP-owned connection capability for synchronous, explicitly exported operations. */
final class SharedTransaction
{
    private const TYPE = 0x50544201;

    public function __construct(private readonly Runtime $runtime) {}

    /** @param \Closure(Value): mixed $operation */
    public function run(int $context, Connection $connection, \Closure $operation): mixed
    {
        return $connection->transaction(fn () => $this->participate($context, $connection, $operation));
    }

    /** Join an existing Laravel transaction without changing savepoint ownership. */
    public function participate(int $context, Connection $connection, \Closure $operation): mixed
    {
        $state = new TransactionScope($connection, $connection->getPdo(), $connection->transactionLevel());
        $this->check($state, $connection);
        $token = $this->runtime->hold($context, self::TYPE, $state);
        try {
            $result = $operation($token);
            $this->check($state, $connection);
            return $result;
        } finally {
            $state->active = false;
            $this->runtime->release($context, self::TYPE, $token);
        }
    }

    /** @param \Closure(Connection): mixed $operation */
    public function execute(int $context, Value $token, Connection $connection, \Closure $operation): mixed
    {
        $state = $this->runtime->resolve($context, self::TYPE, $token);
        if (!$state instanceof TransactionScope) {
            throw self::invalidConnection();
        }
        $this->check($state, $connection);
        return $operation($connection);
    }

    private function check(TransactionScope $state, Connection $connection): void
    {
        if (!$state->active || $state->connection !== $connection || $state->pdo !== $connection->getPdo()
            || $state->level < 1 || $connection->transactionLevel() < $state->level
            || !$state->pdo->inTransaction()) {
            throw self::invalidConnection();
        }
    }

    private static function invalidConnection(): NativeFailure
    {
        return new NativeFailure(7, 'php', 'TRANSACTION_CONNECTION',
            'The requested operation does not use the active PHP-owned transaction.');
    }
}

/** @internal */
final class TransactionScope
{
    public bool $active = true;

    public function __construct(
        public readonly Connection $connection,
        public readonly PDO $pdo,
        public readonly int $level,
    ) {}
}
