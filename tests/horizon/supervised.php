<?php
declare(strict_types=1);

use Illuminate\Support\Facades\Bus;
use Illuminate\Support\Facades\Event;
use Illuminate\Support\Facades\Redis;
use Laravel\Horizon\Contracts\JobRepository;
use Laravel\Horizon\Events\SupervisorLooped;

if ((extension_loaded('larabind') ? 'extension' : 'ffi') !== getenv('FIXTURE_BACKEND')) {
    throw new RuntimeException('Backend did not propagate to an Artisan process.');
}
config(['horizon.defaults' => [], 'horizon.environments' => ['testing' => ['demo' => [
    'connection' => 'redis', 'queue' => ['native'], 'balance' => 'simple',
    'minProcesses' => 1, 'maxProcesses' => 1, 'sleep' => 1, 'timeout' => 2, 'tries' => 2,
]]]]);
if ($argv[1] === 'seed') {
    Bus::dispatch(new ProcessGreeting('before'));
    echo "ready\n";
    return;
}
if ($argv[1] === 'check') {
    $results = Redis::lrange('results', 0, -1);
    if (count($results) < 2 || count(app(JobRepository::class)->getCompleted()) < 2) return;
    $first = Redis::get('supervisor:first');
    $second = Redis::get('supervisor:second');
    [$before, $a, $once] = explode('|', $results[0]);
    [$after, $b, $twice] = explode('|', $results[1]);
    if (!$first || !$second || $first === $second || $before === $after || count($results) !== 2
        || [$a, $once, $b, $twice] !== ['Hello BEFORE', '1', 'Hello RETRY', '2']) {
        throw new RuntimeException('Supervisor or worker replacement did not preserve job semantics.');
    }
    echo "recovered\n";
    return;
}
Event::listen(SupervisorLooped::class, static function (SupervisorLooped $event): void {
    if (!Redis::llen('results')) return;
    // A nonzero supervisor exit after its first job should trigger reprovisioning.
    if (Redis::setnx('supervisor:first', (string) getmypid())) {
        $event->supervisor->terminate(77);
        return;
    }
    if (Redis::get('supervisor:first') !== (string) getmypid()
        && Redis::setnx('supervisor:second', (string) getmypid())) {
        Bus::dispatch(new ProcessGreeting('retry'));
    }
});
exit($app->handleCommand(new Symfony\Component\Console\Input\ArgvInput()));
