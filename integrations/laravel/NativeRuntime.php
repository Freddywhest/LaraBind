<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use LaraBind\Generated\Bindings;
use LaraBind\Runtime;

final class NativeRuntime implements Native
{
    public function __construct(private readonly Runtime $runtime) {}

    public function scope(\Closure $operation): mixed
    {
        return $this->runtime->scope(fn (int $id) => $operation(new Bindings($this->runtime, $id)));
    }
}
