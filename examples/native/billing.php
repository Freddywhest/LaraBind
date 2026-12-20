<?php
namespace App\Billing;

use LaraBind\Attributes\Dto;
use LaraBind\Attributes\Ignore;
use LaraBind\Attributes\Service;

#[Dto]
final readonly class Quote
{
    public function __construct(
        public string $sku,
        public int $cents,
        public \DateTimeImmutable $issuedAt,
    ) {}
}

#[Service]
final class TaxPolicy
{
    public function rateBasisPoints(string $region): int
    {
        return $region === 'EU' ? 2000 : 825;
    }

    #[Ignore]
    public function auditSecret(): string
    {
        return 'never-exported';
    }
}
