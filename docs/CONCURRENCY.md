# Concurrency

Provide bounded native parallel execution for eligible Rust and Go work with request-local result collection. A PHP-facing `LaraBind::parallel` is illustrative. If closures are supported, PHP must evaluate or register them in the owning execution context. Worker threads receive typed call descriptors and transferable values.

Initial contract proposal uses synchronous reentry on the PHP owner for PHP-capable calls. Native parallel tasks remain PHP-free unless a safe owner-thread scheduling and reentrancy protocol is proven. Define allowed nested call patterns, in-flight limits, result ordering, backpressure and deadline semantics. Avoid holding registry or transaction locks while waiting for a callback. Reject unsupported paths immediately. Test waits that may form dependency cycles.

Cancellation is cooperative. A timeout prevents new work or ends the wait according to the API contract. It cannot forcibly interrupt arbitrary native code. Before releasing a scope, tasks must finish or become detached with no references to that scope. Define error aggregation and determinism before publishing the API.

Laravel owns durable queues, scheduling, retries and worker supervision. A queue worker executes its native operation inside its own process. Serialized jobs hold data or framework-supported identifiers and reconstruct their own context.

## Bounded map

The Rust adapter parallel::map and Go adapter parallel.Map accept at most 65,536 inputs and 1 to 32 workers per invocation. They preserve input order, join before returning, and discard partial results on failure. Rust checks an absolute Instant deadline and Go observes context cancellation. Running operations must cooperate. Only pass native data and thread-safe operations. The caller owns the outer application concurrency budget.

Subclass LaraBind Laravel NativeTask and implement execute with generated Bindings. The handle method creates a fresh scope per attempt. Laravel manages dispatch, retries and serialization. See [component tests](../tests/laravel/tasks.php).

## Admission across simultaneous and nested maps

Configure Rust parallel::set_worker_limit and Go parallel.SetWorkerLimit while idle, before serving requests. Each aggregate provider defaults to 32 map workers. Partition a process budget between the enabled providers, for example 4 Rust and 4 Go workers for 8 total. Multiply by worker processes for deployment sizing. These limits count map workers only. Split builds each have independent counters.

Each invocation reserves its full worker count before starting work. Nested invocations compete for remaining capacity and return Capacity or ErrCapacity immediately on exhaustion. No work waits for a parent to release permits. The reservation lasts through the final join, including error and panic paths. Callers must handle admission failure. Existing single calls within their limits are unchanged.

## Worker loss during database queue delivery

A worker can disappear after committing a business change and before acknowledging the job. Keep a stable application operation key in the payload or derive it from the business record. Enforce uniqueness in the same transaction as the effect. A retry can execute native work again. Never rely on native destructors, in-memory state or a callback to undo a committed effect after process death.

Run `python3 tests/laravel/recovery.py` after the Laravel fixture build with PHP POSIX and SIGKILL available. Each disposable worker kills only itself after Rust and Go calls. A fresh worker uses Laravel's test clock to probe the reservation at 59 and 61 seconds with a 60 second retry interval. The SQLite fixture checks rollback before commit and deduplication after commit. The unique key protects this database effect only. External side effects need independent idempotency guarantees.

## Generated worker quotas

Set an integer `worker_budget` in setup.json. Setup and watch divide it evenly
among selected native providers, assigning any remainder to Rust. One provider
accepts 1–32 and two accept 2–64. For example 5 becomes 3 Rust and 2 Go.
Omitting the setting preserves adapter defaults. Each generated aggregate sets
its limit once on registration. Failed initialization prevents registration.
The indexed build.json records worker_limits. Rebuild and restart workers for
changes. Use one aggregate per language and avoid overriding these quotas with
the manual setters. Arbitrary application threads and separate worker processes
are outside this accounting.

### Database-backed task matrix

Run tests/laravel/run.py for SQLite and tests/laravel/drivers.py for disposable
PostgreSQL and MariaDB instances. The database queue exercises scheduling,
retry, chains, batch cancellation and stored failures with both native
providers under extension and FFI. Worker death at the commit boundary was
tested with SQLite. For Redis and Horizon run
`python3 tests/horizon/run.py` with the isolated Composer fixture and pinned
Redis image available locally. On both backends a worker exits after native
execution and before acknowledgement. A new process starts after the
reservation expires. The test checks the failed worker's result and PID,
all 260 completed jobs, expected retry counts, fresh scoped service
instances and Horizon's paginated records. The test harness restarts
workers in this scenario. A separate case runs a real Horizon master,
exits the first supervisor with status 77 after one completion and requires
a different supervisor and worker PID plus a second job completed on attempt
two. Run just this case with `python3 tests/horizon/run.py --supervised`.
Master process outages and autoscaling remain deployment checks.
