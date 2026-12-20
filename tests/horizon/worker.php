<?php
declare(strict_types=1);

use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Queue\Queueable;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Bus;
use Illuminate\Support\Facades\Redis;
use LaraBind\Laravel\LaraBindServiceProvider;
use Laravel\Horizon\Contracts\JobRepository;
use Laravel\Horizon\HorizonServiceProvider;
use Rust\Services\AppService as RustApp;
use Go\Services\AppService as GoApp;

require __DIR__.'/vendor/autoload.php';

final class ProcessGreeting implements ShouldQueue
{
    use Queueable;
    public int $tries = 2;
    public function __construct(public string $name) {}

    public function handle(): void
    {
        static $previous;
        $native = app(LaraBind\Laravel\Native::class);
        if ($previous?->get() === $native) {
            throw new RuntimeException('Scoped native service leaked into another job.');
        }
        $previous = WeakReference::create($native);
        $message = GoApp::greeting(RustApp::normalize($this->name));
        if ($this->name === 'interrupted' && $this->attempts() === 1) {
            Redis::set('terminated', getmypid().'|'.$message);
            exit(77); // Stop after native work, before Laravel acknowledges the reservation.
        }
        if ($this->name === 'retry' && $this->attempts() === 1) {
            throw new RuntimeException('Retry fixture');
        }
        Redis::rpush('results', getmypid().'|'.$message.'|'.$this->attempts());
    }
}

if (defined('LARABIND_HORIZON_FIXTURE')) {
    $base = getcwd();
    $port = getenv('FIXTURE_REDIS_PORT');
    $mode = 'supervised';
    $driver = 'horizon';
} else {
    [, $base, $port, $mode, $driver] = $argv;
}
$app = Application::configure(basePath: $base)->withExceptions()->create();
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
set_exception_handler(static function (Throwable $error) {
    fwrite(STDERR, (string)$error);
    exit(1);
});
$repo = dirname(__DIR__, 2);
$directory = "$repo/target/laravel/application";
$pointer = json_decode(file_get_contents("$directory/current.json"), true, flags: JSON_THROW_ON_ERROR);
config([
    'app.env' => 'testing', 'cache.default' => 'array',
    'logging.default' => 'single', 'queue.failed.driver' => 'null',
    'database.redis' => ['client' => 'predis', 'default' => [
        'host' => '127.0.0.1', 'port' => (int)$port, 'database' => 0,
        'password' => getenv('FIXTURE_REDIS_PASSWORD'),
    ]],
    'queue.default' => 'redis', 'queue.connections.redis' => [
        'driver' => 'redis', 'connection' => 'default', 'queue' => 'native', 'retry_after' => 3,
    ],
    'larabind.bundle' => "$directory/".$pointer['build'], 'larabind.sha256' => $pointer['bundle_sha256'],
]);
if ($driver === 'horizon') $app->register(HorizonServiceProvider::class);
$app->register(LaraBindServiceProvider::class);
if (!extension_loaded('larabind')) {
    $app->bind(LaraBind\VerifiedBackend::class, static function () use ($repo) {
        $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
        return LaraBind\FfiBackend::open("$repo/target/interop/host.$suffix", file_get_contents("$repo/target/interop/host.ffi.h"));
    });
}
if ($mode === 'supervised') {
    require __DIR__.'/supervised.php';
    return;
}
if ($mode === 'enqueue') {
    foreach (['interrupted', ' first ', 'retry', 'last'] as $name) Bus::dispatch(new ProcessGreeting($name));
    for ($i = 0; $i < 256; ++$i) Bus::dispatch(new ProcessGreeting("job-$i"));
    echo "enqueued\n";
} else {
    $status = Artisan::call($driver.':work', ['connection' => 'redis', '--stop-when-empty' => true,
        '--queue' => 'native', '--sleep' => 0, '--tries' => 2, '--timeout' => 2]);
    $pid = getmypid();
    $results = Redis::lrange('results', 0, -1);
    sort($results);
    [$lost, $message] = explode('|', Redis::get('terminated'));
    if ((int)$lost === $pid || $message !== 'Hello INTERRUPTED') {
        throw new RuntimeException('Missing native call from interrupted worker.');
    }
    $expected = ["$pid|Hello FIRST|1", "$pid|Hello LAST|1", "$pid|Hello RETRY|2", "$pid|Hello INTERRUPTED|2"];
    for ($i = 0; $i < 256; ++$i) $expected[] = "$pid|Hello JOB-$i|1";
    sort($expected);
    if ($status || $results !== $expected) {
        throw new RuntimeException(Artisan::output().json_encode($results));
    }
    if ($driver === 'horizon') {
        $total = 0;
        do {
            $page = app(JobRepository::class)->getCompleted($total - 1);
            $total += count($page);
        } while (count($page) === 50 && $total <= count($expected));
        if ($total !== count($expected)) throw new RuntimeException('Horizon completion records missing.');
    }
    echo "verified\n";
}
$app->terminate();
