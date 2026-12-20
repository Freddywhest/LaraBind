---
title: Pass data safely
sidebar_label: Values and ownership
---

Use the PHP signature in your installed bindings. Enable `declare(strict_types=1);` in callers. The binding checks narrower numeric ranges and schema constraints that PHP's types cannot express.

| Data | PHP representation | Common failure |
| --- | --- | --- |
| Boolean or signed integer | `bool` or `int` | Wrong tag or value outside the declared width |
| Unsigned 64-bit integer | `LaraBind\UInt64` | Converting a large value through float |
| Floating point | `float` | Nonfinite input or loss when narrowing to f32 |
| Text | UTF-8 string | Invalid sequence |
| Binary | Byte string | Sending arbitrary bytes through a text parameter |
| Instant | `DateTimeImmutable` | Losing precision below a microsecond |
| List or map | Array matching the binding schema | Incorrect keys, oversized collection or nested mismatch |
| Record or enum | Declared or generated PHP type | Stale field list, unknown variant or cyclic value |

For an identifier above the PHP integer range, preserve its decimal spelling.

```php
$id = \LaraBind\UInt64::fromDecimal('18446744073709551615');
echo $id->toDecimal();
```

Only pass this object to a parameter that declares UInt64. Use the generated representation for optional values. An empty string, an empty collection and an absent value have distinct meanings.

## Value or reference?

A value moves as data. An immutable Rust or Go method receives a transferred value. Capture a returned replacement to observe a change.

A handle refers to an object kept by its owner. It belongs to a specific runtime, context and declared type. Balance explicit retains with releases inside that scope. A handle cannot keep a request alive. Never put one in a queue payload, session, cache or database.

For large files prefer [bounded streams](streams.md) to materializing an entire string.

## Mutable objects

With a provider that declares a counter object, keep related mutations
inside a single callback. Both calls see the same native instance.

```php
use Rust\Objects\CounterObject;

$value = CounterObject::with(10, static function (CounterObject $counter): int {
    $counter->increment();
    return $counter->incrementThroughPeer();
});
```

The counter fixture returns 12. Laravel resolves the runtime automatically.
In standalone PHP pass the active runtime as the last argument. The owner
releases the object on return or exception. Return a value from the callback.
Any attempt to use the object later fails. Cloning and serialization are
disabled. This example requires an object-enabled provider.
