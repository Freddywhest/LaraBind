<?php
declare(strict_types=1);

use Illuminate\Console\Scheduling\Schedule;
use Illuminate\Queue\WorkerOptions;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Event;
use Illuminate\Support\Facades\Bus;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Gate;
use Illuminate\Support\Facades\Notification;
use Illuminate\Support\Facades\Validator;
use Illuminate\Support\Facades\Schema;
use LaraBind\Generated\Bindings;
use LaraBind\Laravel\Native;
use LaraBind\Laravel\NativeTask;

$app = require __DIR__.'/app.php';

for ($i = 0; $i < 2; ++$i) {
    app(Native::class)->scope(function (Bindings $api) {
        check($api->rust_app_can_map(3) && !$api->rust_app_can_map(4), 'Rust quota');
        check($api->go_larabind_local_application_app_CanMap(2)
            && !$api->go_larabind_local_application_app_CanMap(3), 'Go quota');
    });
}

final class Work implements \Illuminate\Contracts\Queue\ShouldQueue
{
    use \Illuminate\Foundation\Queue\Queueable;
    public int $tries = 2;
    public function handle(): void
    {
        if ($this->attempts() === 1) {
            \Rust\Services\AppService::doubled([PHP_INT_MAX]);
            throw new LogicException('overflow accepted');
        }
        $result = \Go\Services\AppService::increment(\Rust\Services\AppService::doubled([3,1,2]));
        event('native.finished', [$result]);
    }
}

final class PipelineStep extends NativeTask
{
    use Illuminate\Bus\Batchable;

    public int $tries = 1;

    public function __construct(public int $value) {}

    protected function execute(Bindings $bindings): void
    {
        if ($this->batch()?->cancelled()) {
            return;
        }
        $value = $this->value;
        $rows = Cache::remember("native.step.$value", 60, static fn () =>
            \Go\Services\AppService::increment(\Rust\Services\AppService::doubled([$value])));
        Log::debug('native.step.finished', ['count' => count($rows)]);
        event('native.finished', [$rows]);
    }
}

final class ReportPolicy
{
    public function view(object $user): bool
    {
        return app(Native::class)->scope(fn ($api) => $api->rust_app_allowed($user->id));
    }
}

final class Report {}

final class Ready extends Illuminate\Notifications\Notification
{
    public function via(object $recipient): array { return [LocalChannel::class]; }
    public function toArray(object $recipient): array
    {
        return app(Native::class)->scope(fn ($api) => [$api->rust_app_normalize(' ready ')]);
    }
}

final class LocalChannel
{
    public function send(object $recipient, Ready $notification): void
    {
        $recipient->message = $notification->toArray($recipient);
    }
}

final class TaskProvider extends Illuminate\Support\ServiceProvider
{
    public function boot(): void
    {
        Gate::policy(Report::class, ReportPolicy::class);
        Validator::extend('eligible', fn ($key, $value) =>
            app(Native::class)->scope(fn ($api) => $api->rust_app_allowed($value)));
        Artisan::command('native:check', function () {
            $this->line(app(Native::class)->scope(fn ($api) => $api->go_larabind_local_application_app_Greeting('CLI')));
        });
    }
}

$app->register(TaskProvider::class);
$recipient = (object)['id' => 7];
check(Gate::forUser($recipient)->allows('view', new Report()), 'policy');
check(Validator::make(['id' => 7], ['id' => 'eligible'])->passes(), 'validator');
check(Validator::make(['id' => 8], ['id' => 'eligible'])->fails(), 'validator denied');
Notification::sendNow($recipient, new Ready());
check($recipient->message === ['READY'], 'notification');
check(Artisan::call('native:check') === 0 && trim(Artisan::output()) === 'Hello CLI', 'command');
require_once __DIR__.'/database_settings.php';
config(['database.default' => 'tasks', 'database.connections.tasks' => fixtureConnection(),
        'queue.default' => 'database', 'queue.connections.database' => [
            'driver'=>'database', 'connection'=>'tasks', 'table'=>'jobs', 'queue'=>'default', 'retry_after'=>60,
        ]]);
Schema::create('jobs', function ($table) {
    $table->id();
    $table->string('queue');
    $table->longText('payload');
    $table->unsignedTinyInteger('attempts');
    $table->unsignedInteger('reserved_at')->nullable();
    $table->unsignedInteger('available_at');
    $table->unsignedInteger('created_at');
});
$results = [];
$errors = [];
Event::listen('native.finished', static function ($result) use (&$results) { $results[] = $result; });
Event::listen(Illuminate\Queue\Events\JobExceptionOccurred::class,
    static function ($event) use (&$errors) { $errors[] = $event->exception; });
$schedule = app(Schedule::class);
$schedule->job(new Work())->everyMinute();
check(Artisan::call('schedule:run') === 0 && app('queue')->size() === 1, 'scheduled job');
$worker = app('queue.worker');
$options = new WorkerOptions(sleep: 0, maxTries: 2);
$worker->runNextJob('database', 'default', $options);
check(count($errors) === 1 && $errors[0] instanceof LaraBind\NativeFailure && $results === []
    && app('queue')->size() === 1, 'native failure released for retry');
$worker->runNextJob('database', 'default', $options);
check($results === [[7,3,5]] && app('queue')->size() === 0, 'successful retry and ordered results');
config(['queue.batching.database' => 'tasks', 'queue.batching.table' => 'job_batches']);
Schema::create('job_batches', function ($table) {
    $table->string('id')->primary();
    $table->string('name');
    foreach (['total_jobs', 'pending_jobs', 'failed_jobs', 'created_at'] as $field) {
        $table->integer($field);
    }
    $table->longText('failed_job_ids');
    $table->mediumText('options')->nullable();
    $table->integer('cancelled_at')->nullable();
    $table->integer('finished_at')->nullable();
});
$failed = [];
$logs = [];
Event::listen(Illuminate\Queue\Events\JobFailed::class,
    static function ($event) use (&$failed) { $failed[] = $event->exception; });
Event::listen(Illuminate\Log\Events\MessageLogged::class, static function ($event) use (&$logs) {
    if ($event->message === 'native.step.finished') {
        $logs[] = $event->context;
    }
});
$next = static fn () => $worker->runNextJob('database', 'default', $options);
Bus::chain([new PipelineStep(1), new PipelineStep(2)])->dispatch();
$next();
check($results === [[7,3,5], [3]] && app('queue')->size() === 1, 'chain continuation');
$next();
check(Cache::get('native.step.2') === [5] && $logs === [['count'=>1], ['count'=>1]], 'cache and structured logging');
Bus::chain([new PipelineStep(PHP_INT_MAX), new PipelineStep(3)])->dispatch();
$next();
check(count($failed) === 1 && $failed[0] instanceof LaraBind\NativeFailure
    && app('queue')->size() === 0 && !Cache::has('native.step.3'), 'permanent failure stops chain');
$batch = Bus::batch([new PipelineStep(4), new PipelineStep(5)])->dispatch();
$next();
check($batch->fresh()->pendingJobs === 1, 'partial batch');
$next();
check($batch->fresh()->finished() && $results === [[7,3,5], [3], [5], [9], [11]], 'batch results');
$cancelled = Bus::batch([new PipelineStep(6)])->dispatch();
$cancelled->cancel();
$next();
check(!Cache::has('native.step.6') && app('queue')->size() === 0, 'cancelled batch');
config(['queue.failed' => ['driver' => 'database-uuids', 'database' => 'tasks', 'table' => 'failed_jobs']]);
Schema::create('failed_jobs', function ($table) {
    $table->id();
    $table->string('uuid')->unique();
    $table->text('connection');
    $table->text('queue');
    $table->longText('payload');
    $table->longText('exception');
    $table->timestamp('failed_at');
});
Bus::dispatch(new PipelineStep(PHP_INT_MAX));
check(Artisan::call('queue:work', ['connection'=>'database', '--once'=>true, '--sleep'=>0]) === 0, 'queue worker');
$failer = app('queue.failer');
$records = $failer->all();
check(count($records) === 1 && str_contains($records[0]->exception, LaraBind\NativeFailure::class)
    && $records[0]->queue === 'default', 'stored failure');
check(Artisan::call('queue:retry', ['id' => [$records[0]->id]]) === 0
    && count($failer->all()) === 0 && app('queue')->size() === 1, 'requeued failed task');
$next();
check(count($failer->all()) === 1 && app('queue')->size() === 0, 'repeat failure recorded');
foreach (['failed_jobs', 'job_batches', 'jobs'] as $table) {
    Schema::drop($table);
}
$app->terminate();
echo "Laravel tasks passed\n";
