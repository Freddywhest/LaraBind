<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

final class ReleaseCatalog
{
    public static function target(): string
    {
        return PHP_OS_FAMILY.'-'.php_uname('m').'-'.PHP_VERSION.'-'.(PHP_ZTS ? 'zts' : 'nts');
    }

    /** The distribution and its key must come from the trusted Composer source. */
    public static function options(string $root): array
    {
        $profiles = [];
        foreach (['plain', 'official', 'off'] as $rust) {
            foreach (['plain', 'official', 'off'] as $go) {
                $profile = "$rust-$go";
                $file = $root.'/'.self::target()."/$profile/release.json";
                if ($profile !== 'off-off' && is_file($file)) {
                    $profiles[$profile] = $file;
                }
            }
        }
        return $profiles;
    }
}
