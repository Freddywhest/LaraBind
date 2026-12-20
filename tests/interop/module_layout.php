<?php

declare(strict_types=1);

function moduleLayout(): string
{
    $layout = getenv('LARABIND_LAYOUT');
    if ($layout === false) {
        return getenv('LARABIND_SPLIT') === '1' ? 'legacy-split' : 'base';
    }
    if (!in_array($layout, ['aggregate', 'split'], true)) {
        throw new InvalidArgumentException('Choose the aggregate or split layout.');
    }
    return $layout;
}

/** @return list<string> */
function modulePaths(string $out, string $suffix, string $layout): array
{
    return match ($layout) {
        'aggregate' => ["$out/packaging/aggregate/rust.$suffix", "$out/packaging/aggregate/go.$suffix"],
        'split' => array_map(
            static fn (string $name): string => "$out/packaging/split/$name.$suffix",
            ['rust', 'go', 'rust-secondary', 'go-secondary'],
        ),
        'legacy-split' => ["$out/rust.$suffix", "$out/go.$suffix", "$out/rust-split.$suffix", "$out/go-split.$suffix"],
        default => ["$out/rust.$suffix", "$out/go.$suffix"],
    };
}
