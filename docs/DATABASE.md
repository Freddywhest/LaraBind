# Database and ORM

Support both Eloquent proxies and native Rust and Go ORMs. Eloquent calls use PHP's model, scopes, relations, casts, events and connection handling as supported by the proxy. Native models may be exported to PHP or the other language, with a defined conversion or reference contract. PHP owns migrations by default. Projects may explicitly assign separate schema ownership and coordinate native migrations if supported.

| Mode | Transaction contract |
| --- | --- |
| Shared | Laravel PHP opens the transaction. Participating operations run through the same physical connection and active transaction context. The host owns commit, rollback and supported nesting. |
| Native | Rust or Go owns its connection and operations. Its changes follow that connection's transaction rules. PHP cannot roll them back through its separate connection. |

A shared-transaction token is request-scoped, connection-specific and checked at dispatch. Candidate design uses PHP execution through an adapter. A native ORM participates only if its adapter demonstrably uses the active transaction and preserves lifecycle, isolation and error semantics. Reject unsupported participation before any write. Propagate failures to the outer transaction boundary according to the host's rollback policy. Define savepoint, multiple-connection, concurrent access and after-commit behavior before exposing them.

Run tests that write from PHP, Rust and Go, fail after native work and verify rollback from an independent connection. Include commit, nesting per driver, misuse with independent connections, stale contexts and framework model behavior. MySQL, PostgreSQL and SQLite are candidate validation targets.

The shared transaction fixtures use the PHP connection. Both CLI backends passed with Illuminate Database 13.46.0 and SQLite. The transaction capability expires when its transaction callback leaves, even when the underlying retained token remains live.

EloquentGateway registers a named application operation taking a transaction handle and text argument. Provide a model prototype and an operation returning a boolean. Each invocation creates a fresh model and validates its connection against SharedTransaction before dispatch. The operation is trusted application code responsible for its query and authorization. See [SQLite replay](../tests/laravel/database.php).

## Relation operations

EloquentGateway::registerRelation binds a persisted parent, a trusted PHP relation factory and a boolean operation to an export ID. The caller provides the transaction capability and text input. The gateway reloads the parent through its scoped query on each call and verifies parent identity, related model connection and query connection before invoking the operation. Use a side-effect-free factory and delegate writes to the operation. Neither a relation name nor arbitrary SQL is selected by the native caller. Laravel owns casts, events and rollback. Ordinary saving and saved events may run even when a later step rolls back. Use Laravel after-commit behavior for external effects.

The shared transaction fixture creates an entry through hasMany, reads belongsTo, attaches and detaches featured entries through belongsToMany and updates and deletes notes through morphMany with a morphTo inverse. These nested operations are application code inside the selected callback. The gateway validates the outer relation. Applications must keep subsequent writes on the same connection. The test observes updating, updated, deleting and deleted on both the committed and aborted paths. DB::afterCommit runs once for each committed native write and never for the aborted ones.

The shared transaction callback fixture also traverses hasOne and hasManyThrough. It tests soft deletion, restoration, event delivery during rolled-back operations and the final visible and trashed rows on all three drivers. These operations use normal Eloquent APIs inside registered PHP callbacks.

## Schema ownership and independent commits

PHP migrations own shared tables by default. The [SQLite example](../tests/laravel/orm/check.php)
creates records through a PHP migration. The official Rust and Go model
calls each open their own connection. In a deferred PHP transaction, both
complete before PHP takes its first write lock. PHP then inserts a row and
throws. A separate PDO connection sees both native commits and no PHP row.
Changing the order can introduce lock contention. To roll back the entire
operation, route writes through the shared connection gateway instead.

### Opt-in native migration procedure

For dedicated SQLite files, use an explicit CLI migration plan. See the [deployment example](../website/docs/database.md).
Setup and request handling never run native migrations automatically.
For a separately managed
schema, record its connection, schema or table set, owner language, migration
history table and compatible application versions in the deployment plan.
Assign one writer for schema changes. Reject ambiguous ownership before
applying any migration. Do not give request workers migration permissions.

1. Inventory the current database version and take a restore point. Verify
   the previous worker generation still accepts the additive changes.
2. Serialize migration execution through the owner's normal deployment
   mechanism. Apply additions before activating dependent workers. Keep the
   owner's history independent of Laravel's migration repository.
3. Verify expected columns, indexes and constraints from each participating
   connection. A failed check blocks worker activation. On partial DDL,
   inspect actual state and use the owner's recovery procedure.
4. Drain old workers and finish data backfills before dropping obsolete
   schema. Rolling back a worker bundle does not undo schema mutations.

Required validation before claiming automation includes conflicting owners,
concurrent runners, interrupted DDL, repeat execution, version drift and
backward-compatible worker rollback on each supported driver.

### SQLite owner handoff

The independent ORM fixture is a conformance experiment on a temporary
database. During stress testing overlapping SQLite implementations produced
a bus error in Rust during WAL checkpointing and a separate run detected
lost writes and a malformed file. Awaiting the Rust pool close alone did
not make overlapping PDO readers safe. The test awaits Rust shutdown,
closes Go connections and disconnects observers before repeated ownership
changes. It verifies every value in order and runs PRAGMA integrity_check.
The earlier deferred transaction demonstration remains a narrow diagnostic.

Do not use independent SQLite libraries on one application file. Route
shared SQLite operations through PHP or allocate separate files to each
independent owner. A native module can open an arbitrary file, so the
runtime cannot enforce this for trusted user code.
