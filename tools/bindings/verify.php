<?php

declare(strict_types=1);

use LaraBind\Bundle;
use LaraBind\ExtensionBackend;
use LaraBind\FfiBackend;

$root = dirname(__DIR__, 2);
require "$root/adapters/php/Runtime.php";
require "$root/adapters/php/Bundle.php";
if ($argv[3] !== '') {
    require $argv[3];
}

try {
    if (isset($argv[4], $argv[5])) {
        require "$root/php-ffi/FfiBackend.php";
        $backend = FfiBackend::open($argv[4], file_get_contents($argv[5]));
    } else {
        require "$root/php-extension/ExtensionBackend.php";
        $backend = new ExtensionBackend();
    }
    $runtime = Bundle::open($backend, $argv[1], $argv[2]);
    $runtime->scope(static function (int $context): void {});
    $runtime->close();
} catch (Throwable $error) {
    fwrite(STDERR, "Bundle startup failed: " . $error->getMessage() . PHP_EOL);
    exit(1);
}

echo "\nLaraBind bundle verified\n";
