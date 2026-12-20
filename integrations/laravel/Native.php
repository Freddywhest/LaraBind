<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

interface Native
{
    /** The generated imports are valid for this synchronous operation only. */
    public function scope(\Closure $operation): mixed;
}
