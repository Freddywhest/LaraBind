<?php
declare(strict_types=1);

use Illuminate\Foundation\Application;
use Illuminate\Queue\Events\Looping;
use LaraBind\Laravel\LaraBindServiceProvider;
use Rust\Services\AppService;

require getenv('TEST_AUTOLOAD');
$app = Application::configure(basePath: __DIR__)->withExceptions()->create();
$kernel = $app->make(Illuminate\Contracts\Console\Kernel::class);
$kernel->bootstrap();
$app->register(LaraBindServiceProvider::class);
config(['queue.default' => 'sync', 'cache.default' => 'array']);
$app['events']->listen(Looping::class, static function (): void {
    file_put_contents(__DIR__.'/observed', getmypid().' '.AppService::echo('first')."\n", FILE_APPEND);
});
exit($kernel->handle(new Symfony\Component\Console\Input\ArgvInput(), new Symfony\Component\Console\Output\ConsoleOutput()));
