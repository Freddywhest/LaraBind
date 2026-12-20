<?php
declare(strict_types=1);

$repo = dirname(__DIR__, 2);
require "$repo/adapters/php/Runtime.php";
require "$repo/adapters/php/Bundle.php";
require "$repo/php-extension/ExtensionBackend.php";

$runtime = LaraBind\Bundle::open(new LaraBind\ExtensionBackend(), getenv('LARABIND_BUNDLE'),
    getenv('LARABIND_BUNDLE_SHA256'));
$version = $runtime->scope(static fn (int $scope): int =>
    (new LaraBind\Generated\Bindings($runtime, $scope))->rust_demo_version());
$index = (int) getenv('LARABIND_WORKER_INDEX');
$count = (int) getenv('LARABIND_WORKER_COUNT');
if ($version === 3 && $index === $count - 1) {
    $runtime->close();
    exit(5);
}
$event = static function (string $action) use ($version, $argv, $index, $count): void {
    file_put_contents($argv[1], json_encode([$action, $version, getmypid(), $index, $count], JSON_THROW_ON_ERROR) . "\n", FILE_APPEND);
};
pcntl_async_signals(true);
pcntl_signal(SIGTERM, static function () use ($event, $runtime): never {
    $runtime->close();
    $event('stop');
    exit(0);
});
$event('start');
touch(getenv('LARABIND_READY_FILE'));
while (true) {
    usleep(50000);
}
