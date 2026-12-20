<?php
declare(strict_types=1);

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\Schema;
use Illuminate\Support\Facades\DB;
use Rust\Services\ModelService as RustRecords;
use Go\Services\ModelsService as GoRecords;

$app = require dirname(__DIR__).'/app.php';
final class Record extends Model
{
    public $timestamps = false;
}

$file = getenv('LARABIND_TEST_DB');
$directory = dirname(__DIR__, 3).'/target/laravel/orm';
$current = json_decode(file_get_contents("$directory/current.json"), true, flags: JSON_THROW_ON_ERROR);
config(['database.default' => 'models', 'database.connections.models' => ['driver'=>'sqlite', 'database'=>$file],
    'larabind.bundle' => "$directory/".$current['build'], 'larabind.sha256' => $current['bundle_sha256']]);
$migration = new class extends Migration {
    public function up(): void
    {
        Schema::create('records', static function ($table) {
            $table->id();
            $table->string('name');
        });
    }
    public function down(): void { Schema::drop('records'); }
};
require __DIR__.'/ownership.php';
ownership($file);
$migration->up();
try {
    DB::disconnect('models');
    check(RustRecords::store('Rust record') === 'Rust record', 'Laravel Rust model persistence');
    check(GoRecords::store('Go record') === 'Go record', 'Laravel Go model persistence');
    DB::reconnect('models');
    check(Record::orderBy('id')->pluck('name')->all() === ['Rust record', 'Go record'], 'Eloquent read');
    DB::disconnect('models');
    DB::reconnect('models');
    // SQLite begins a deferred transaction. Let the independent connections
    // commit before PHP takes its first write lock on the same database.
    $rollback = new RuntimeException('rollback fixture');
    try {
        DB::transaction(static function () use ($rollback) {
            check(RustRecords::store('Rust independent') === 'Rust independent', 'Rust commit');
            check(GoRecords::store('Go independent') === 'Go independent', 'Go commit');
            Record::query()->insert(['name' => 'PHP rollback']);
            throw $rollback;
        });
        throw new LogicException('Expected rollback');
    } catch (RuntimeException $failure) {
        if ($failure !== $rollback) {
            throw $failure;
        }
    }
    $observer = new PDO('sqlite:'.$file);
    check($observer->query('SELECT name FROM records ORDER BY id')->fetchAll(PDO::FETCH_COLUMN)
        === ['Rust record', 'Go record', 'Rust independent', 'Go independent'], 'independent ORM commits');
    // End all PHP reads before rotating independent SQLite owners.
    $observer = null;
    DB::disconnect('models');
    $rounds = (int)(getenv('LARABIND_ORM_ROUNDS') ?: 10);
    check($rounds >= 1 && $rounds <= 1000, 'invalid stress budget');
    for ($i = 0; $i < $rounds; ++$i) {
        check(RustRecords::store("rust-$i") === "rust-$i", 'Rust worker release');
        check(GoRecords::store("go-$i") === "go-$i", 'Go worker release');
    }
    $observer = new PDO('sqlite:'.$file);
    $expected = ['Rust record', 'Go record', 'Rust independent', 'Go independent'];
    for ($i = 0; $i < $rounds; ++$i) {
        array_push($expected, "rust-$i", "go-$i");
    }
    check($observer->query('SELECT name FROM records ORDER BY id')->fetchAll(PDO::FETCH_COLUMN)
        === $expected, 'lost or reordered writes');
    check($observer->query('PRAGMA integrity_check')->fetchColumn() === 'ok', 'SQLite integrity');
    echo "Native ORM persistence passed\n";
} finally {
    $observer = null;
    DB::reconnect('models');
    $app->terminate();
    $migration->down();
}
