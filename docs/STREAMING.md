# Streaming and large-data interoperability

## Proposed contract

Use typed in-process stream and iterator handles for incremental transfer. Initial design is pull-based for readers and iterators. Writers accept bounded chunks and report partial writes. The exact ABI representation remains open.

| Capability | Proposed semantics |
| --- | --- |
| Binary reader | Read into a caller-owned bounded buffer or return an owned chunk with an explicit release. Distinguish bytes, EOF, temporary unavailability and error. A short read does not imply EOF. |
| Binary writer | Report bytes accepted and status separately. Retrying uses only the unaccepted remainder. Support flush and close where the underlying writer provides them. |
| Typed iterator | Yield one typed item or a bounded batch. Keep end-of-iteration distinct from an error or a nullable item. Do not prefetch without a bounded demand policy. |
| Large files and uploads | PHP validates and authorizes an upload or file open, then passes a stream capability. Keep the file with its owner, enforce sizes and avoid granting arbitrary path access. Spooling, if selected, uses bounded authorized storage and deterministic cleanup. |
| Streamed responses | Laravel owns headers, status, response body and client disconnect. Its standard streaming response pulls from the native reader. After commitment, a terminal error stops output and is logged with correlation data. |
| Chunked processing | Preserve byte order and binary contents, including NULs. Use checked 64-bit totals and bounded chunk sizes. Seek, known size and replay are opt-in capabilities. |

## Backpressure and lifetime

Consumers determine pull rate. If a push adapter is introduced, enforce explicit byte and item limits, bounded in-flight chunks and cooperative readiness or cancellation. A producer cannot hold a PHP-owned resource or interpreter lock while waiting on another runtime. Apply deadlines and limits before new work. Sync borrowed chunks expire at return or advance, according to the negotiated contract. Async or retained chunks require ownership transfer or copying. Limit concurrent access to one reader or writer per handle unless the adapter explicitly supports more.

Keep cleanup idempotent at the handle layer. Close at EOF or early consumer termination, and cancel on error, deadline, disconnect or scope teardown. Track who owns files, temporary spools, buffers and iterators. Stop outstanding work or detach it only after removing request-owned references. Cross-thread reads of PHP streams require validated owner-context dispatch. Attempts to resume a stale iterator or stream must fail before entering its owner.

## Acceptance fixtures

Use deterministic input with checksum validation across all declared directions. Cover empty and partial chunks, binary data, unknown length, a stream of at least 1 GiB, early iteration exit, slow consumers, partial writes, upstream errors, cancellation, disconnect and request teardown. Assert queue and buffer bounds, stable memory across repeated runs, and handle, allocation and temporary-file counts returning to baseline. Test upload and streamed response behavior under a real PHP web SAPI while the native calls use the ABI inside the worker.

## Synchronous PHP-owned transfers

ChunkPump::run takes an iterator factory, total input limit, transform, writer and optional cancellation check. The factory transfers ownership of a fresh iterator. Each input and transformed block is limited to 64 KiB. The writer returns a positive accepted byte count. The pump drains the entire block before advancing. A failed or stalled writer stops the transfer. The Laravel upload response uses this path with the native transform inside a live scope. See [stream tests](../tests/laravel/stream.php).

### Cooperative deadlines

ChunkPump::run and Laravel Transfer::response accept an optional absolute `deadlineNs` in the process monotonic clock, for example `hrtime(true) + 5_000_000_000`. The pump checks before starting the source, after each pull, before writes and before advancing the iterator. Expiry and cancellation throw RuntimeException and unwind the owned generator. A blocked read, write or native transform must return before a checkpoint can act. Configure independent I/O timeouts for blocking resources.

## Native-owned streams

Use NativeStream with a Runtime and the open, pull and close export IDs implementing the pull protocol. Call items inside Runtime::scope with the context, typed opening arguments, maximum payload bytes and maximum item count. Optionally specify deadlineNs and a cancellation closure. Consume one item before advancing. Release a retained generator on early exit. PHP closes the native handle at EOF, on failure or when the generator is destroyed within scope. Scope exit invalidates retained readers. A resumed abandoned generator fails the host context check. Rust stream::pull accepts Read and Go stream.New wraps io.ReadCloser. Check tests/interop/streams.php for direct and forwarded examples.

Set LARABIND_STREAM_STRESS=1 for tests/interop/check.php to add mixed-owner reader contention and 1 GiB transfers. The test suspends readers synchronously on the owning PHP thread. It checks per-reader cleanup and PHP heap growth. Process-wide native allocator measurements remain open.

## Generate PHP readers

Run `python3 tools/bindings/larabind.py streams tests/bindings/streams.json > target/Streams.php`
after creating target. Generate in a staging directory and only deploy after
success. Each JSON list entry names a method, the positive signed 64-bit IDs
open, pull and close, and up to 16 ordered open params (i64, bytes, text,
bool or f64). An open returns a handle. A pull takes that handle and returns
bytes. Close takes the handle and releases it. Treat this file
as trusted build input and pin it with the matching provider version.
The compiler validates the declaration structure and ID conflicts. It cannot
prove that the IDs in a separately built library implement the intended
protocol. Verify each combination in integration tests before deployment.

Require the generated file and NativeStream.php. Instantiate
`new LaraBind\Generated\Streams($runtime, $scope)` inside Runtime::scope.
Pass the open arguments followed by limit in bytes, maxItems, optional
absolute hrtime deadlineNs and optional cancelled closure. Iterate inside
that scope. Drop a retained generator on early exit so its finally block runs.
See [the executable example](../tests/bindings/streams.php).

### PHP callback validation

Before opening a reader, PHP compares registered provider signatures
against the opening arguments, handle result, binary pull and single-handle
close. A close result is ignored. On matching hosts this includes
Rust and Go registrations. Older hosts check native calls at dispatch. In PHP, an error during the pull loop takes precedence
over a simultaneous close error. A close failure after normal EOF propagates.
