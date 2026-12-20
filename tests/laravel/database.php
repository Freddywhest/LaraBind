<?php
declare(strict_types=1);

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Event;
use Illuminate\Support\Facades\Schema;
use LaraBind\Laravel\EloquentGateway;
use LaraBind\Laravel\Native;
use LaraBind\Laravel\SharedTransaction;
use LaraBind\NativeFailure;
use LaraBind\Runtime;
use LaraBind\Value;
use LaraBind\VerifiedBackend;
require_once __DIR__.'/vendor/autoload.php';

final class NativeGroup extends Model
{
    public $timestamps = false;
    public function entries() { return $this->hasMany(NativeEntry::class); }
    public function details() { return $this->hasManyThrough(NativeDetail::class, NativeEntry::class); }
    public function featured() { return $this->belongsToMany(NativeEntry::class, 'native_features'); }
    public function foreignEntries() { return $this->hasMany(ForeignEntry::class); }
}

final class ForeignEntry extends Model
{
    protected $connection = 'other';
    protected $table = 'native_entries';
}

final class NativeNote extends Model
{
    public $timestamps = false;
    protected $fillable = ['body'];
    public function subject() { return $this->morphTo(); }
}

final class NativeDetail extends Model
{
    use Illuminate\Database\Eloquent\SoftDeletes;
    public $timestamps = false;
    protected $fillable = ['label'];
}

final class NativeEntry extends Model
{
    public $timestamps = false;
    protected $fillable = ['name', 'enabled'];
    public function detail() { return $this->hasOne(NativeDetail::class); }
    public function notes() { return $this->morphMany(NativeNote::class, 'subject'); }
    public function group() { return $this->belongsTo(NativeGroup::class, 'native_group_id'); }
    protected function casts(): array { return ['enabled' => 'boolean']; }
}

$app = require __DIR__.'/app.php';
$file = getenv('LARABIND_FIXTURE_SOCKET') ? null : tempnam(sys_get_temp_dir(), 'larabind-db');
require_once __DIR__.'/database_settings.php';
$settings = fixtureConnection($file);
config(['database.default' => 'owner', 'database.connections.owner' => $settings,
    'database.connections.other' => $settings]);
$migration = new class extends Migration {
    public function up(): void
    {
        Schema::create('native_groups', static function (Blueprint $table): void { $table->id(); });
        Schema::create('native_entries', static function (Blueprint $table): void {
            $table->id();
            $table->foreignId('native_group_id')->nullable()->constrained('native_groups');
            $table->string('name');
            $table->boolean('enabled');
        });
        Schema::create('native_details', static function (Blueprint $table): void {
            $table->id();
            $table->foreignId('native_entry_id')->unique()->constrained('native_entries');
            $table->string('label');
            $table->softDeletes();
        });
        Schema::create('native_features', static function (Blueprint $table): void {
            $table->foreignId('native_group_id')->constrained('native_groups');
            $table->foreignId('native_entry_id')->constrained('native_entries');
            $table->primary(['native_group_id', 'native_entry_id']);
        });
        Schema::create('native_notes', static function (Blueprint $table): void {
            $table->id();
            $table->morphs('subject');
            $table->string('body');
        });
    }
    public function down(): void
    {
        foreach (['native_details', 'native_notes', 'native_features', 'native_entries', 'native_groups'] as $table) {
            Schema::drop($table);
        }
    }
};
try {
    $migration->up();
    $rows = [
        \Rust\Services\AppService::entryFields('rust', true),
        \Go\Services\AppService::entryFields('go', false),
    ];
    check($rows === [['rust', 'true'], ['go', 'false']], 'native model conversion');
    $observer = DB::connection('other')->getPdo();
    $read = fn () => $observer->query('SELECT name FROM native_entries ORDER BY id')->fetchAll(PDO::FETCH_COLUMN);
    $host = new Runtime(app(VerifiedBackend::class));
    $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
    foreach (['rust', 'go'] as $role) {
        $host->load(dirname(__DIR__, 2)."/target/interop/$role.$suffix");
    }
    $gateway = new EloquentGateway($host);
    $events = [];
    NativeEntry::created(static function ($entry) use (&$events) { $events[] = $entry->name; });
    $group = NativeGroup::create();
    $hooks = [];
    NativeEntry::saving(static function ($entry) use (&$hooks) { $hooks[] = "saving:$entry->name"; });
    NativeEntry::saved(static function ($entry) use (&$hooks) { $hooks[] = "saved:$entry->name"; });
    $changes = [];
    foreach (['updating', 'updated', 'deleting', 'deleted'] as $event) {
        NativeNote::$event(static function ($note) use (&$changes, $event) {
            $changes[] = $event;
        });
    }
    $lifecycle = [];
    foreach (['trashed', 'restoring', 'restored'] as $event) {
        Event::listen("eloquent.$event: ".NativeDetail::class, static function ($model) use (&$lifecycle, $event) {
            $lifecycle[] = "$event:$model->label";
        });
    }
    $committed = [];
    $related = static function ($relation, string $name) use ($group, &$committed): bool {
        DB::afterCommit(static function () use (&$committed, $name) { $committed[] = $name; });
        $child = $relation->create(['name' => $name, 'enabled' => $name === 'rust']);
        $parent = $relation->getParent();
        $detail = $child->detail()->create(['label' => $name]);
        $detail->delete();
        if ($child->detail()->exists() || $parent->details()->whereKey($detail)->exists()
            || !$child->detail()->onlyTrashed()->sole()->is($detail)) {
            return false;
        }
        if ($name === 'rust') {
            $detail->restore();
            if (!$parent->details()->whereKey($detail)->sole()->is($detail)) {
                return false;
            }
        }
        $parent->featured()->attach($child);
        $note = $child->notes()->create(['body' => 'draft']);
        $note->update(['body' => $name]);
        if (!$note->fresh()->subject->is($child) || !$parent->featured()->whereKey($child)->exists()) {
            return false;
        }
        if ($name === 'go') {
            $parent->featured()->detach($child);
            $note->delete();
        }
        return $child->fresh()->enabled === ($name === 'rust')
            && $child->group->is($group) && $relation->whereKey($child)->exists();
    };
    $write = static function (NativeEntry $model, string $name): bool {
        $model->fill(['name' => $name, 'enabled' => $name === 'rust']);
        return $model->saveOrFail() && $model->fresh()->enabled === ($name === 'rust');
    };
    $gateway->registerRelation(77, 'app.entries.create', $group, fn ($parent) => $parent->entries(), $related);
    $gateway->registerRelation(79, 'app.entries.foreign', $group, fn ($parent) => $parent->foreignEntries(),
        static fn () => throw new LogicException('cross-connection relation reached application'));
    $gateway->register(80, 'app.entries.direct', new NativeEntry(), $write);
    $gateway->register(78, 'app.entries.independent', (new NativeEntry())->setConnection('other'), $write);
    $tx = new SharedTransaction($host);
    $rustWriter = $gateway->writer(17);
    $goWriter = $gateway->writer(27);
    try {
        $rustWriter('outside');
        throw new RuntimeException('Accepted outside a transaction');
    } catch (LogicException $error) {
        check(str_contains($error->getMessage(), 'DB::transaction'), 'outside transaction diagnostic');
    }
    DB::transaction(function () use ($rustWriter, $goWriter, $rows, $read, &$committed) {
        NativeEntry::create(['name' => 'php', 'enabled' => true]);
        $rustWriter($rows[0][0]);
        $goWriter($rows[1][0]);
        check(DB::transactionLevel() === 1, 'native operation changed transaction depth');
        check($committed === [], 'premature after-commit callback');
        check($read() === [], 'independent isolation');
    });
    try {
        DB::transaction(function () use ($rustWriter, $goWriter, $gateway) {
            $rustWriter('rust');
            $goWriter('go');
            $gateway->writer(18)('foreign');
        });
        throw new RuntimeException('Expected transaction connection rejection');
    } catch (NativeFailure $error) {
        check($error->nativeCode === 'TRANSACTION_CONNECTION', 'cross-connection write');
    }
    check($read() === ['php', 'rust', 'go'], 'DB rollback across both native writers');
    $host->scope(function (int $scope) use ($host, $tx, $read, $rows, &$events, &$committed) {
        $create = function (Value $token) use ($host, $scope, $rows) {
            NativeEntry::create(['name' => 'php', 'enabled' => true]);
            foreach ([17, 27] as $index => $id) {
                $result = $host->invoke($scope, $id, [$token, new Value(Value::TEXT, $rows[$index][0])]);
                check($result->data === true, 'native to Eloquent read and write');
            }
        };
        $expected = ['php', 'rust', 'go'];
        check($events === [...$expected, 'rust', 'go'] && $read() === $expected, 'events and committed rows');
        foreach (['PANIC', 'TRANSACTION_CONNECTION'] as $failure) {
            try {
                $tx->run($scope, DB::connection(), function ($token) use ($host, $scope, $failure, $create) {
                    if ($failure === 'PANIC') {
                        $create($token);
                        $host->invoke($scope, 25);
                    } else {
                        $host->invoke($scope, 18, [$token, new Value(Value::TEXT, 'foreign')]);
                    }
                });
                throw new RuntimeException('Expected failure');
            } catch (NativeFailure $error) {
                check($error->nativeCode === $failure, 'wrong rollback cause '.$error->nativeCode);
            }
            check($read() === $expected && !in_array('foreign', $events, true), 'rollback or foreign write');
        }
    });
    check($committed === ['rust', 'go'], 'after-commit callbacks must exclude rolled back work');
    $cycle = ['updating', 'updated', 'updating', 'updated', 'deleting', 'deleted'];
    $detailCycle = ['trashed:rust', 'restoring:rust', 'restored:rust', 'trashed:go'];
    check($lifecycle === [...$detailCycle, ...$detailCycle, ...$detailCycle], 'soft delete and restoration events');
    check($group->details()->sole()->label === 'rust'
        && NativeDetail::onlyTrashed()->sole()->label === 'go', 'through scope and rollback');
    check($changes === [...$cycle, ...$cycle, ...$cycle], 'model events for both committed and rolled back work');
    check($group->featured()->pluck('name')->all() === ['rust'], 'pivot attach, detach and rollback');
    check(NativeNote::sole()->body === 'rust', 'polymorphic update, delete and rollback');
    check($hooks === array_merge(...array_map(fn ($name) => ["saving:$name", "saved:$name"], $events)), 'save lifecycle');
    check($group->entries()->orderBy('id')->pluck('name')->all() === ['rust','go'], 'relation rollback');
    $host->scope(function ($scope) use ($tx, $host) {
        try {
            $tx->run($scope, DB::connection(), function ($token) use ($host, $scope) {
                $args = [$token, new Value(Value::TEXT, 'rollback')];
                check($host->invoke($scope, 80, $args)->data, 'direct model operation');
                $host->invoke($scope, 79, $args);
            });
            throw new LogicException('foreign relation accepted');
        } catch (NativeFailure $error) {
            check($error->nativeCode === 'TRANSACTION_CONNECTION', 'relation connection guard');
        }
    });
    check($read() === ['php', 'rust', 'go'], 'direct rollback');
    $migration->down();
    check(!Schema::hasTable('native_entries'), 'migration reversal');
    echo "Eloquent transaction passed\n";
} finally {
    if (isset($host)) {
        $host->close();
    }
    $app->terminate();
    DB::disconnect();
    DB::disconnect('other');
    if ($file !== null) {
        unlink($file);
    }
}
