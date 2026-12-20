<?php
declare(strict_types=1);

use LaraBind\Laravel\SqliteMigrationPlan;
use Rust\Services\ModelService as RustRecords;
use Go\Services\ModelsService as GoRecords;

function ownership(string $file): void
{
    $rust = "$file.rust";
    $go = "$file.go";
    touch($rust);
    touch($go);
    $never = static fn () => throw new Error('Migration ran before validation');
    check((new SqliteMigrationPlan([$file]))->apply() === [], 'default PHP ownership');
    symlink($rust, "$rust.alias");
    foreach ([
        static fn () => (new SqliteMigrationPlan([$file], $file))->apply($never),
        static fn () => (new SqliteMigrationPlan([$file], $rust, "$rust.alias"))->apply($never, $never),
        static fn () => (new SqliteMigrationPlan([$file], $rust))->apply(),
    ] as $conflict) {
        try {
            $conflict();
            throw new Error('Ownership conflict accepted');
        } catch (InvalidArgumentException) {}
    }
    link($rust, "$rust.hard");
    try {
        (new SqliteMigrationPlan([$file], $rust))->apply($never);
        throw new Error('Hard link accepted');
    } catch (InvalidArgumentException) {
        unlink("$rust.hard");
    }
    symlink($rust, $go.'.larabind-migration.lock');
    try {
        (new SqliteMigrationPlan([$file], null, $go))->apply(null, $never);
        throw new Error('Symlink lock accepted');
    } catch (LogicException) {
        unlink($go.'.larabind-migration.lock');
    }
    $plan = new SqliteMigrationPlan([$file], $rust, $go);
    $lock = fopen($go.'.larabind-migration.lock', 'c+');
    check(flock($lock, LOCK_EX), 'hold competing lock');
    try {
        $plan->apply($never, $never);
        throw new Error('Concurrent migration accepted');
    } catch (RuntimeException $failure) {
        check(str_contains($failure->getMessage(), 'Another deployment'), 'lock failure');
    } finally {
        fclose($lock);
    }
    $migrateRust = static function (string $path) use ($rust): int {
        check(realpath($rust) === $path, 'rust target');
        return RustRecords::migrateOwned();
    };
    $migrateGo = static function (string $path) use ($go): int {
        check(realpath($go) === $path, 'go target');
        return GoRecords::migrateOwned();
    };
    // Simulate an interruption between independently committed owners.
    $stop = new RuntimeException('stop');
    try {
        $plan->apply($migrateRust, static fn () => throw $stop);
        throw new Error('Deployment failure swallowed');
    } catch (RuntimeException $failure) {
        check($failure === $stop, 'original migration error');
    }
    check($plan->apply($migrateRust, $migrateGo) === ['rust'=>0, 'go'=>1], 'resume');
    check($plan->apply($migrateRust, $migrateGo) === ['rust'=>0, 'go'=>0], 'migration replay');
    try {
        (new SqliteMigrationPlan([$go]))->apply();
        throw new Error('Native database reassigned to PHP');
    } catch (LogicException) {}
    try {
        (new SqliteMigrationPlan([$file], $go, $rust))->apply($never, $never);
        throw new Error('Owner drift accepted');
    } catch (LogicException) {}
    foreach (['rust'=>$rust, 'go'=>$go] as $owner=>$path) {
        $db = new PDO("sqlite:$path");
        check($db->query('SELECT count(*) FROM migrations')->fetchColumn() === 1, 'independent history');
        check($db->query("SELECT id, label FROM {$owner}_items")->fetchAll() === [], 'expected schema');
        check($db->query('PRAGMA integrity_check')->fetchColumn() === 'ok', 'migration integrity');
        $db = null;
    }
}
