<?php
declare(strict_types=1);

use Illuminate\Foundation\Application;
use Illuminate\Support\Facades\Artisan;
use LaraBind\Laravel\LaraBindServiceProvider;
use Rust\Services\AppService as RustApp;
use Go\Services\AppService as GoApp;

require __DIR__.'/vendor/autoload.php';
$app = Application::configure(basePath: $argv[1])->withExceptions()->create();
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$app->register(LaraBindServiceProvider::class);
if (in_array($argv[2], ['services', 'table'], true)) {
    $status = Artisan::call('larabind:services', ['--json' => $argv[2] === 'services']);
    echo Artisan::output();
    $app->terminate();
    exit($status);
}
if ($argv[2] === 'call') {
    echo GoApp::echo(RustApp::echo('Hello Laravel'));
    $app->terminate();
    exit;
}
if ($argv[2] === 'interactive') {
    set_exception_handler(static function (Throwable $e) { fwrite(STDERR, (string) $e); exit(1); });
    config(['larabind_distribution.path' => $argv[1].'/releases']);
    $tester = new Symfony\Component\Console\Tester\CommandTester(Artisan::all()['larabind:setup']);
    $tester->setInputs(['plain', 'plain']);
    $status = $tester->execute([], ['interactive' => true]);
    echo $tester->getDisplay();
    exit($status);
}
$options = ['settings' => $argv[1].'/larabind-release.json'];
if (in_array($argv[2], ['wizard', 'mismatch', 'missing'], true)) {
    config(['larabind_distribution.path' => $argv[1].'/releases']);
    $options = match ($argv[2]) {
        'wizard' => [],
        'mismatch' => ['--rust' => 'official', '--go' => 'off'],
        'missing' => ['--rust' => 'off', '--go' => 'plain'],
    };
}
if (isset($argv[3])) $options['--ini'] = array_slice($argv, 3);
$status = Artisan::call('larabind:setup', $options);
echo Artisan::output();
exit($status);
