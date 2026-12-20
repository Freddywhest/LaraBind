<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Queue\Queueable;

/** Queue application identifiers and data. Resolve native resources on each attempt. */
abstract class NativeTask implements ShouldQueue
{
    use Queueable;

    final public function handle(Native $native): void
    {
        $native->scope($this->execute(...));
    }

    abstract protected function execute(\LaraBind\Generated\Bindings $bindings): void;
}
