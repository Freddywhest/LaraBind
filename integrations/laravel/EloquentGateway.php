<?php

declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\Relation;
use LaraBind\NativeFailure;
use LaraBind\Runtime;
use LaraBind\Value;

/** Register a model-specific operation with an application-selected export ID. */
final class EloquentGateway
{
    private readonly SharedTransaction $transactions;

    public function __construct(private readonly Runtime $runtime)
    {
        $this->transactions = new SharedTransaction($runtime);
    }

    /**
     * Bind a trusted native (transaction, text) -> bool operation once.
     * The caller supplies ordinary data inside DB::transaction.
     * @return \Closure(string): void
     */
    public function writer(int $export, ?string $connection = null): \Closure
    {
        return function (string $input) use ($export, $connection): void {
            $owner = \Illuminate\Support\Facades\DB::connection($connection);
            if ($owner->transactionLevel() < 1) {
                throw new \LogicException('Use DB::transaction on the selected connection.');
            }
            $this->runtime->scope(function (int $context) use ($owner, $export, $input): void {
                $this->transactions->participate($context, $owner, function (Value $token) use ($context, $export, $input): void {
                    $result = $this->runtime->invoke($context, $export, [$token, new Value(Value::TEXT, $input)]);
                    if ($result->tag !== Value::BOOL || $result->data !== true) {
                        throw new NativeFailure(7, 'php', 'TRANSACTION_WRITE', 'Native write did not succeed.');
                    }
                });
            });
        };
    }

    /**
     * Export one relation on a PHP-selected persisted parent. Resolve it anew
     * inside each transaction so ordinary scopes and model events still apply.
     *
     * @param \Closure(Model):Relation $relation
     * @param \Closure(Relation,string):bool $operation
     */
    public function registerRelation(int $id, string $name, Model $parent,
        \Closure $relation, \Closure $operation): void
    {
        $key = $parent->getKey();
        if (!$parent->exists || $key === null) {
            throw new \InvalidArgumentException('A persisted relation parent is required.');
        }
        $prototype = $parent->newInstance();
        $prototype->setConnection($parent->getConnection()->getName());
        $this->register($id, $name, $prototype,
            static function (Model $model, string $input) use ($key, $relation, $operation): bool {
                $owner = $model->newQuery()->findOrFail($key);
                $binding = $relation($owner);
                $connection = $model->getConnection();
                if (!$binding instanceof Relation || $binding->getParent() !== $owner
                    || $binding->getRelated()->getConnection() !== $connection
                    || $binding->getQuery()->getQuery()->getConnection() !== $connection) {
                    throw new NativeFailure(7, 'php', 'TRANSACTION_CONNECTION',
                        'The relation must use the selected parent and transaction connection.');
                }
                return $operation($binding, $input);
            });
    }

    /** @param \Closure(Model,string):bool $operation */
    public function register(int $id, string $name, Model $prototype, \Closure $operation): void
    {
        $this->runtime->register(
            $id,
            $name,
            [Value::HANDLE, Value::TEXT],
            Value::BOOL,
            function (int $context, array $args) use ($prototype, $operation): Value {
                $model = $prototype->newInstance();
                $result = $this->transactions->execute(
                    $context,
                    $args[0],
                    $model->getConnection(),
                    static fn() => $operation($model, $args[1]->data)
                );
                if (!is_bool($result)) {
                    throw new \UnexpectedValueException('Model operation must return a boolean.');
                }
                return new Value(Value::BOOL, $result);
            }
        );
    }
}
