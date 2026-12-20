<?php
declare(strict_types=1);

use Illuminate\Queue\WorkerOptions;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Bus;
use Illuminate\Support\Facades\DB;
use LaraBind\Generated\Bindings;
use LaraBind\Laravel\NativeTask;

$app = require __DIR__.'/app.php';

final class RecoverTask extends NativeTask
{
    public int $tries = 2;

    public function __construct(public string $point) {}

    protected function execute(Bindings $bindings): void
    {
        $attempt = $this->attempts();
        DB::transaction(function () use ($bindings, $attempt) {
            $result = $bindings->go_larabind_local_application_app_Increment($bindings->rust_app_doubled([20]));
            check($result === [41], 'invalid native result');
            // The operation key is stable across deliveries. Never apply a committed effect twice.
            DB::statement('insert into effects values (?, ?, ?) on conflict(operation) do nothing',
                ['invoice-1', $result[0], $attempt]);
            if ($attempt === 1 && $this->point === 'before') {
                posix_kill(getmypid(), SIGKILL);
            }
        });
        if ($attempt === 1 && $this->point === 'after') {
            posix_kill(getmypid(), SIGKILL);
        }
        check($attempt === 2, 'unexpected delivery');
    }
}

config(['database.default' => 'tasks', 'database.connections.tasks' => ['driver'=>'sqlite', 'database'=>$argv[1]],
    'queue.default'=>'database', 'queue.connections.database'=>[
        'driver'=>'database', 'connection'=>'tasks', 'table'=>'jobs', 'queue'=>'default', 'retry_after'=>60,
    ]]);
$options = new WorkerOptions(sleep: 0, maxTries: 2);
$worker = app('queue.worker');
if ($argv[2] === 'recover') {
    $reservation = DB::table('jobs')->sole();
    check($reservation->attempts === 1 && $reservation->reserved_at !== null, 'lost reservation');
    Carbon::setTestNow(Carbon::createFromTimestamp($reservation->reserved_at + 59));
    $worker->runNextJob('database', 'default', $options);
    check(DB::table('jobs')->sole()->attempts === 1, 'early redelivery');
    Carbon::setTestNow(Carbon::createFromTimestamp($reservation->reserved_at + 61));
} else {
    Bus::dispatch(new RecoverTask($argv[2]));
}
$worker->runNextJob('database', 'default', $options);
check(DB::table('jobs')->count() === 0, 'retry did not finish');
$app->terminate();
echo "recovered\n";
