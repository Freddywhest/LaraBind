<?php
declare(strict_types=1);

require __DIR__ . '/../feasibility/laravel/fixture.php';
$repo = dirname(__DIR__, 2);
require_once "$repo/adapters/php/Bundle.php";
require_once "$repo/adapters/php/Runtime.php";
require_once "$repo/php-extension/ExtensionBackend.php";
require_once "$repo/php-ffi/FfiBackend.php";
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$backend = $argv[1] === 'extension'
    ? new LaraBind\ExtensionBackend()
    : LaraBind\FfiBackend::open("$repo/target/interop/host.$suffix", file_get_contents("$repo/target/interop/host.ffi.h"));
$runtime = LaraBind\Bundle::open($backend, $argv[2], basename($argv[2]));
try {
    $runtime->scope(static function (int $scope) use ($runtime, $argv): void {
        $bindings = new LaraBind\Generated\Bindings($runtime, $scope);
        foreach (array_slice($argv, 3) as $role) {
            $result = $role === 'rust' ? $bindings->rust_demo_slug('Hello LaraBind')
                : $bindings->go_larabind_local_laravel_go_probe_app_Slug('Hello LaraBind');
            equals('hello-larabind', $result, "$role application export");
        }
    });
} finally {
    $runtime->close();
}
