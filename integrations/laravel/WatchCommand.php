<?php
declare(strict_types=1);

namespace LaraBind\Laravel;

use Illuminate\Console\Command;
use Symfony\Component\Process\ExecutableFinder;

final class WatchCommand extends Command
{
    protected $signature = 'larabind:watch {settings=native/setup.json}';
    protected $description = 'Supervise development workers and refresh their bindings on source changes';

    public function handle(): int
    {
        $settings = realpath($this->argument('settings'));
        $python = (new ExecutableFinder())->find('python3');
        if (!$this->laravel->environment('local', 'testing') || !$settings || !$python ||
            !function_exists('pcntl_exec') || PHP_SAPI !== 'cli') {
            $this->error('Watch requires a local development workspace, PHP CLI with pcntl and Python 3.');
            return self::FAILURE;
        }
        $script = dirname(__DIR__, 2).'/tools/bindings/artisan_watch.py';
        // Replace the foreground command so the supervisor owns signals and drains children.
        pcntl_exec($python, [$script, $settings, PHP_BINARY, base_path('artisan'), extension_loaded('larabind') ? 'loaded' : 'load']);
        $this->error('Unable to start the LaraBind supervisor.');
        return self::FAILURE;
    }
}
