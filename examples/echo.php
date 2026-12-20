<?php
declare(strict_types=1);

use LaraBind\{Bundle, ExtensionBackend, FfiBackend, Generated\Bindings};

$root = dirname(__DIR__);
require "$root/adapters/php/Runtime.php";
require "$root/adapters/php/Bundle.php";
require "$root/php-extension/ExtensionBackend.php";
require "$root/php-ffi/FfiBackend.php";

if ($argc !== 3 || !in_array($argv[1], ['extension', 'ffi'], true)) {
    throw new InvalidArgumentException('Usage: echo.php extension|ffi /path/to/project');
}
// Local demonstration only. In production use a separately trusted digest.
$output = $argv[2].'/build';
$pointer = json_decode(file_get_contents("$output/current.json"), true, flags: JSON_THROW_ON_ERROR);
$lib = "$root/target/interop";
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$backend = $argv[1] === 'extension' ? new ExtensionBackend()
    : FfiBackend::open("$lib/host.$suffix", file_get_contents("$lib/host.ffi.h"));
$runtime = Bundle::open($backend, $output.'/'.$pointer['build'], $pointer['bundle_sha256']);
try {
    $result = $runtime->scope(static function (int $scope) use ($runtime): string {
        $api = new Bindings($runtime, $scope);
        return $api->go_larabind_local_application_app_Echo($api->rust_app_echo('Hello LaraBind'));
    });
    echo $result, PHP_EOL;
} finally {
    $runtime->close();
}
