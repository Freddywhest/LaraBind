<?php
declare(strict_types=1);

use Demo\MathService;
use Illuminate\Config\Repository;
use Illuminate\Foundation\Application;
use LaraBind\ExtensionBackend;
use LaraBind\FfiBackend;
use LaraBind\Generated\Bindings;
use LaraBind\Laravel\LaraBindServiceProvider;
use LaraBind\NativeFailure;
use LaraBind\Runtime;
use LaraBind\VerifiedBackend;

require __DIR__.'/vendor/autoload.php';
require __DIR__.'/../bindings/fixture/service.php';

$root = dirname(__DIR__, 2).'/target/interop';
$suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
$app = new Application(__DIR__);
$app->instance('config', new Repository(['larabind' => [
    'bundle' => $argv[2], 'sha256' => hash_file('sha256', $argv[2].'/bundle.json'),
]]));
$app->instance(VerifiedBackend::class, $argv[1] === 'extension' ? new ExtensionBackend()
    : FfiBackend::open("$root/host.$suffix", file_get_contents("$root/host.ffi.h")));
$app->register(LaraBindServiceProvider::class);
$app->scoped(MathService::class, static fn () => new MathService(41));
$runtime = $app->make(Runtime::class);
try {
    for ($i = 0; $i < 3; ++$i) {
        $runtime->scope(static function (int $scope) use ($runtime): void {
            $api = new Bindings($runtime, $scope);
            if ($api->php_Demo_MathService_Instance(1) !== 42) throw new RuntimeException('Stale service.');
            $api->php_Demo_MathService_Reset();
            if ($api->php_Demo_MathService_Instance(1) !== 1) throw new RuntimeException('Lost service state.');
        });
        $app->forgetScopedInstances();
    }
    $app->instance(MathService::class, new stdClass());
    try {
        $runtime->scope(fn ($scope) => (new Bindings($runtime, $scope))->php_Demo_MathService_Instance(1));
        throw new RuntimeException('Invalid service accepted.');
    } catch (NativeFailure $failure) {
        if ($failure->status !== 7) throw $failure;
    }
} finally {
    $runtime->close();
}
echo "scoped services passed\n";
