---
title: Choose a transaction boundary
sidebar_label: Database
---

Suppose an order update must roll back together with its ledger entry. Route both operations through the same Laravel connection. Two connections pointing at the same database still have separate transactions.

## Shared writes

Keep your existing Laravel transaction. For a bundle with registered
transaction-aware writes, bind the operations once in your integration
and pass the resulting callables into application code.

```php
use Illuminate\Support\Facades\DB;

DB::transaction(function () use ($rustWriter, $goWriter) {
    NativeEntry::create(['name' => 'php', 'enabled' => true]);
    $rustWriter('rust');
    $goWriter('go');
});
```

In this example each writer forwards one string to a registered Eloquent
operation. Laravel controls commit and rollback. Let failures escape the
closure. A false result, expired transaction or mismatched connection throws.
Do not send a writer to a queue.

### Bind an operation

Obtain each writer with `$gateway->writer($exportId)` on the EloquentGateway
that registered the matching callbacks. Use the ID from the trusted native
provider. The provider must accept a transaction capability and text and
return a boolean. This adapter is specific to that signature. Ordinary
scalar exports cannot automatically join database transactions. A named
connection requires the same name as the second argument to writer and
the same Laravel connection for the transaction.

`EloquentGateway::register` binds a model operation. `registerRelation` binds a persisted parent, relation factory and operation. Authorize inside your application and keep related writes on the same connection. Model events can fire before rollback. Schedule external effects only after commit.

## Independent native models

Native ORM calls may own their connection. In the SQLite fixture, both native writes survived a later PHP rollback. Use an independent connection only when that outcome is acceptable. PHP owns migrations by default. Coordinate schema changes separately from worker replacement.

:::danger[Use one SQLite owner per database file]
Overlapping independent SQLite implementations caused a crash and lost
writes in disposable stress tests. Route all shared SQLite operations
through one PHP-owned connection. Give independent native models separate
database files. A successful rollback test alone does not demonstrate
safe concurrent file access.
:::

## Deploying separate SQLite schemas

Run shared migrations with Laravel. For dedicated SQLite files you can
invoke independent migrators from a trusted CLI deployment command. The
following example assumes your signed release provides two migration
methods accepting the canonical database path and returning a count.

```php
use LaraBind\Laravel\SqliteMigrationPlan;
use Rust\Services\CatalogService;
use Go\Services\LedgerService;

$plan = new SqliteMigrationPlan(
    php: [database_path('database.sqlite')],
    rust: database_path('catalog.sqlite'),
    go: database_path('ledger.sqlite'),
);

$counts = $plan->apply(
    rust: static fn (string $path): int => CatalogService::migrate($path),
    go: static fn (string $path): int => LedgerService::migrate($path),
);
```

List every PHP-owned database. For one native language, omit the other
file and callback. Create and back up the files before deploying. Each
migrator must use the supplied path, maintain its own history and close
connections before returning. Use a private local directory and preserve
the adjacent `.larabind-migration.lock` files. These record ownership
across runs. Only cooperating deployments honor their advisory locks.

Rust runs first. If Go fails, Rust's changes remain committed. Inspect
both histories, correct the failure, rerun the plan and verify the schema
before activating workers. Keep migration privileges out of request
workers. Setup never runs these callbacks.
