<?php

declare(strict_types=1);

namespace LaraBind\Attributes;

use Attribute;

#[Attribute(Attribute::TARGET_CLASS | Attribute::TARGET_METHOD | Attribute::TARGET_FUNCTION)]
final readonly class Ignore {}

#[Attribute(Attribute::TARGET_CLASS)]
final readonly class Service {}

#[Attribute(Attribute::TARGET_CLASS)]
final readonly class Dto {}

#[Attribute(Attribute::TARGET_CLASS)]
final readonly class Handle {}

#[Attribute(Attribute::TARGET_METHOD)]
final readonly class Source
{
    public function __construct(public string $file, public int $line) {}
}

foreach ([Ignore::class, Service::class, Dto::class, Handle::class] as $attributeType) {
    $legacyAttribute = 'PolyBind\\Attributes\\' . substr($attributeType, strlen(__NAMESPACE__) + 1);
    if (!class_exists($legacyAttribute, false)) {
        class_alias($attributeType, $legacyAttribute);
    }
}
unset($attributeType, $legacyAttribute);
