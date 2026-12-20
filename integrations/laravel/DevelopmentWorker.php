<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Console\Command;
use Illuminate\Queue\Events\Looping;
use LaraBind\Runtime;

/** @internal Child of the local development supervisor. */
final class DevelopmentWorker extends Command
{
    protected $signature = 'larabind:work';
    protected $hidden = true;

    public function handle(): int
    {
        $ready = getenv('LARABIND_READY_FILE');
        $root = getenv('LARABIND_BUNDLE');
        $digest = getenv('LARABIND_BUNDLE_SHA256');
        if (!$this->laravel->environment('local', 'testing') || !$ready || !$root || !$digest ||
            basename($root) !== $digest || basename($ready) !== 'ready' ||
            realpath(dirname($ready, 2)) !== realpath(dirname($root)) ||
            $this->laravel->resolved(Runtime::class)) {
            $this->error('Start a fresh local development worker through larabind:watch.');
            return self::FAILURE;
        }
        config(['larabind.bundle' => $root, 'larabind.sha256' => $digest]);
        $this->laravel->make(Runtime::class);
        $this->laravel['events']->listen(Looping::class, static function () use ($ready): void {
            static $started = false;
            if (!$started) {
                $file = fopen($ready, 'x');
                if (!$file) {
                    throw new \RuntimeException('Cannot signal worker readiness.');
                }
                fclose($file);
                $started = true;
            }
        });
        return $this->call('queue:work', ['--sleep' => 1]);
    }
}
