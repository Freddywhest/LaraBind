<?php
declare(strict_types=1);

use Illuminate\Foundation\Application;
use Illuminate\Support\Facades\Artisan;
use LaraBind\Laravel\LaraBindServiceProvider;
use Rust\Services\AppService as RustApp;
use Go\Services\AppService as GoApp;

require __DIR__.'/vendor/autoload.php';
[, $root, $operation, $rust, $go] = $argv;
$app = Application::configure(basePath: $root)->withExceptions()->create();
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$app->register(LaraBindServiceProvider::class);
config(['larabind_distribution.path' => $root.'/releases']);
if ($operation === 'setup') {
    $status = Artisan::call('larabind:setup', ['--rust' => $rust, '--go' => $go, '--no-interaction' => true]);
    echo Artisan::output();
    exit($status);
}
foreach ([RustApp::class => $rust, GoApp::class => $go] as $class => $mode) {
    if (class_exists($class) !== ($mode !== 'off')) {
        throw new RuntimeException("Unexpected service availability $class");
    }
    if ($mode === 'plain' && $class::echo('Hello World') !== 'Hello World') {
        throw new RuntimeException('Plain call failed');
    }
    if ($mode === 'official' && $class::slug('Hello World') !== 'hello-world') {
        throw new RuntimeException('Official slug failed');
    }
}
$app->terminate();
echo "verified $rust-$go";
