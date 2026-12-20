---
title: Run work in queues
sidebar_label: Jobs and concurrency
---

Use Laravel for durable work. Use the native parallelism already offered by a bundle for bounded computation inside a single job.

## A queued call

This illustrative job uses the plain echo bundle. It stores the latest result under a stable cache key, so redelivery replaces that entry.

```php
<?php
namespace App\Jobs;

use Illuminate\Support\Facades\Cache;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Queue\Queueable;
use Rust\Services\AppService;

final class CacheGreeting implements ShouldQueue
{
    use Queueable;

    public function __construct(public string $key) {}

    public function handle(): void
    {
        $text = AppService::echo('Hello');
        Cache::put($this->key, $text, 300);
    }
}
```

Dispatch with `CacheGreeting::dispatch('native.greeting')`. The worker needs the same pinned bundle and backend as the application. Each imported service call opens a fresh scope. Serialize application identifiers only.

## Retry safely

A worker can die after committing a write but before acknowledging the job. Store an operation key with the effect in the same transaction and enforce uniqueness. A duplicate delivery should find the prior outcome. Release handles before returning from each attempt.

## Size your workers

Check `worker_limits` in build.json when present. An application budget of five with both languages enabled assigns three Rust and two Go map workers per process. Four PHP workers with that configuration can reserve up to twenty map workers. This count excludes other runtime threads.

Nested maps share each provider's quota. Exhaustion can fail immediately. Reduce per-call concurrency or queue pressure before retrying. Queue tests cover Laravel database and Redis workers. Horizon workers also ran the same imported services on Redis.

## Redis and Horizon

Use your Laravel Redis connection and existing job classes. Install the same
release for the worker as for the application. A retry invokes the current
worker's native services again. Pin compatible releases while old jobs drain.
The local test ran Horizon 5.52.0 and Predis 3.8.2 with Laravel 13.46.0.
A worker stopped after the Rust and Go calls and before acknowledgement.
A replacement worker ran those calls again after the reservation expired.
Use a durable idempotency key for side effects such as charges. A retry
can repeat a successful native call.

In a separate local test the Horizon master replaced a supervisor that
exited after one completed job. A new worker completed the next job on its
second attempt. Both the extension and FFI passed. Monitor the master
process independently. Test master recovery, dashboard access and
autoscaling in your deployment.

## Development workers

For local application maintainers with a provisioned native source
workspace, `php artisan larabind:watch` monitors the workspace and
regenerates bindings on changes. It requires PHP CLI with pcntl and a
development toolchain. Applications using precompiled releases skip this
step. Without a custom worker command the watcher starts a Laravel queue
worker. Use a dedicated local queue and a development environment. A failed
build leaves the last good worker active. Successful replacements have a
short restart gap. Do not dispatch live jobs to a development queue.
