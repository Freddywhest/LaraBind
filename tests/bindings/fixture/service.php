<?php
declare(strict_types=1);
namespace Demo {
    function Add(int $left, int $right): int { return $left + $right; }
    function Decorate(string $text): string { return "php:" . $text; }
    /** @param list<string> $input
     * @return list<string>
     */
    function TextList(array $input): array { return $input; }
    /** @param array<string, string> $input
     * @return array<string,string>
     */
    function TextMap(array $input): array { return $input; }
    function MaybeText(?string $value): ?string { return $value; }
    function Done(): void {}
    function Fails(): int { throw new \RuntimeException("fixture"); }
    function ConfiguredOut(int $value): int { return $value; }

    #[Other('bracket ]'), \LaraBind\Attributes\Ignore]
    function Ignored(int $value): int { return $value; }

    function Unsupported(int|string $value): mixed { return $value; }

    #[\LaraBind\Attributes\Service]
    final class MathService
    {
        public static function Optional(?int $value): ?int { return $value; }
        /** @param list<int> $values
         * @return list<int>
         */
        public static function Reverse(array $values): array { return array_reverse($values); }
        #[\LaraBind\Attributes\Ignore]
        public static function Ignored(): int { return 0; }
        private static function Hidden(): int { return 0; }
        public function __construct(private int $base = 40) {}
        public function Instance(int $input): int { return $this->base + $input; }
        public function Reset(): void { $this->base = 0; }
        #[\LaraBind\Attributes\Ignore]
        public function Skip(): int { return 0; }
        protected function Secret(): int { return 0; }
    }
    class Internal {
        public function Hidden(): int { return 0; }
    }

    #[\LaraBind\Attributes\Ignore]
    class IgnoredClass { public static function Ignored(): int { return 0; } }
    function Defaulted(int $value = 1): int { return $value; }
    if (false) { function Conditional(int $value): int { return $value; } }
}
namespace { function GlobalFlag(bool $value): bool { return !$value; } }
