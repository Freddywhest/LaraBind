<?php
declare(strict_types=1);

$repo = dirname(__DIR__, 2);
require "$repo/adapters/php/Runtime.php";
require "$repo/adapters/php/Bundle.php";
require "$repo/php-extension/ExtensionBackend.php";
require "$repo/php-ffi/FfiBackend.php";

$directory = getenv('LARABIND_RELEASE_ROOT', true);
$digest = getenv('LARABIND_RELEASE_PIN', true);
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$backend = extension_loaded('larabind') ? new LaraBind\ExtensionBackend() :
    LaraBind\FfiBackend::open("$repo/target/interop/host.$suffix", file_get_contents("$repo/target/interop/host.ffi.h"));
$runtime = LaraBind\Bundle::open($backend, "$directory/$digest", $digest);
try {
    $result = $runtime->scope(static function (int $scope) use ($runtime) {
        $client = new LaraBind\Generated\Bindings($runtime, $scope);
        return $client->go_larabind_local_application_app_Echo($client->rust_app_echo('worker'));
    });
    echo json_encode([getmypid(), $digest, $result], JSON_THROW_ON_ERROR);
} finally {
    $runtime->close();
}
