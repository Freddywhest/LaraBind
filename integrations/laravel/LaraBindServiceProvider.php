<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Support\ServiceProvider;
use LaraBind\Bundle;
use LaraBind\Runtime;
use LaraBind\VerifiedBackend;

final class LaraBindServiceProvider extends ServiceProvider
{
    public function register(): void
    {
        $this->app->bindIf(VerifiedBackend::class, static fn () => new \LaraBind\ExtensionBackend());
        $this->app->singleton(Runtime::class, static function ($app): Runtime {
            $root = $app['config']->get('larabind.bundle', $app['config']->get('polybind.bundle'));
            $digest = $app['config']->get('larabind.sha256', $app['config']->get('polybind.sha256'));
            if (!is_string($root) || !is_string($digest) || !preg_match('/^[a-f0-9]{64}$/D', $digest)) {
                throw new \InvalidArgumentException('Configure a pinned LaraBind bundle and SHA-256 digest.');
            }
            return Bundle::open($app->make(VerifiedBackend::class), $root, $digest,
                static fn (string $class): object => $app->make($class),
                $app['config']->get('larabind.cause_codes', []));
        });
        $this->app->scoped(Native::class, NativeRuntime::class);
        spl_autoload_register([ServiceImports::class, 'load']);
    }

    public function boot(): void
    {
        if ($this->app->runningInConsole()) {
            $this->commands([SetupCommand::class, ServicesCommand::class, WatchCommand::class, DevelopmentWorker::class]);
        }
        $this->app->terminating(function (): void {
            if ($this->app->resolved(Runtime::class)) {
                $this->app->make(Runtime::class)->close();
                $this->app->forgetInstance(Runtime::class);
                $this->app->forgetInstance(Native::class);
            }
        });
    }
}
