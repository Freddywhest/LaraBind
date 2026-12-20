<?php
declare(strict_types=1);

use LaraBind\Bundle;
use LaraBind\FfiBackend;
use LaraBind\ExtensionBackend;
use LaraBind\Generated\Bindings;
use LaraBind\NativeFailure;

$root = dirname(__DIR__, 2);
require "$root/adapters/php/Runtime.php";
require "$root/adapters/php/Bundle.php";
require $argv[4] ?? __DIR__ . '/fixture/service.php';

$backendName = $argv[1];
if ($backendName === 'extension') {
    require "$root/php-extension/ExtensionBackend.php";
    $backend = new ExtensionBackend();
} else {
    require "$root/php-ffi/FfiBackend.php";
    $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
    $backend = FfiBackend::open("$root/target/interop/host.$suffix", file_get_contents("$root/target/interop/host.ffi.h"));
}
$scenario = $argv[3];
if ($scenario === 'native-retry') {
    $manifest = json_decode(file_get_contents($argv[2] . '/manifest.json'), true, flags: JSON_THROW_ON_ERROR);
    $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
    $provider = $argv[2] . "/native/rust.$suffix";
    try {
        $backend->loadVerified($provider, str_repeat('0', 64));
        throw new RuntimeException('Mismatched provider was registered.');
    } catch (NativeFailure $error) {
        if ($error->status !== 2) throw $error;
    }
    $backend->loadVerified($provider, hash('sha256', $manifest['sha256'] . ':rust'));
    $backend->close();
    echo "Mismatch rejected before registration\n";
    exit(0);
}

$digest = $scenario === 'pin' ? str_repeat('0', 64) : hash_file('sha256', $argv[2] . '/bundle.json');
try {
    $runtime = Bundle::open($backend, $argv[2], $digest,
        static fn (string $type): object => new $type(41));
} catch (Throwable $error) {
    $expected = match ($scenario) {
        'pin', 'tampered' => str_contains($error->getMessage(), 'artifact digest mismatch'),
        'wrong-role' => $error instanceof NativeFailure && $error->status === 2,
        'php-method', 'php-ignored' => str_contains($error->getMessage(), 'PHP export method does not match'),
        'php-signature' => str_contains($error->getMessage(), 'PHP export signature does not match'),
        'manifest' => str_contains($error->getMessage(), 'Invalid LaraBind export manifest'),
        'signature' => str_contains($error->getMessage(), 'Invalid or duplicate LaraBind manifest signature'),
        'unsafe-code' => str_contains($error->getMessage(), 'Invalid native error mapping'),
        'bad-receiver' => str_contains($error->getMessage(), 'Invalid native receiver signature'),
        'missing-provider' => str_contains($error->getMessage(), 'provider roles do not match'),
        default => false,
    };
    if (!$expected) throw $error;
    echo "$backendName rejected $scenario\n";
    exit(0);
}
try {
    if (!in_array($scenario, ['good', 'modules'], true)) {
        throw new RuntimeException("Invalid test bundle accepted: $scenario");
    }
    $runtime->scope(static function (int $scope) use ($runtime, $scenario): void {
        $bindings = new Bindings($runtime, $scope);
        if ($scenario === 'modules' && $bindings->rust_demo_math_rates_fee(84) !== 42) {
            throw new RuntimeException('Wrong nested Rust module result.');
        }
        if ($scenario === 'modules') {
            foreach ([41, 42] as $input) {
                if ($bindings->go_larabind_local_binding_fixture_app_Contextual($input) !== $input + 1) {
                    throw new RuntimeException('Invalid nested dispatch or caller lifetime.');
                }
            }
        }
        if ($bindings->php_Demo_MathService_Instance(1) !== 42
            || $bindings->rust_demo_add(12, 30) !== 42
            || $bindings->go_larabind_local_binding_fixture_app_Optional(-42) !== -42
            || $bindings->php_Demo_MathService_Reverse([1, 2]) !== [2, 1]) {
            throw new RuntimeException('Verified bundle gave an unexpected result.');
        }
    });
} finally {
    $runtime->close();
}
echo "$backendName accepted verified bundle\n";
