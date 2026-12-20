# Performance

Reduce fixed boundary cost with direct native calls, ahead-of-time bindings, persistent worker registration and cached dispatch. Select lazy module initialization only where lifecycle safety and cold latency are known. Transfer compatible buffers without copying when ownership permits. Use calls of meaningful granularity, batching and stable typed payloads to avoid repeated conversions and language crossings.

The built-in profiler should report per-language and per-export call counts, nesting, timings, conversion and copy costs, callback frequency and slow hops. Correlate Laravel traces without capturing payloads. Investigate Telescope, Debugbar, OpenTelemetry and IDE integrations under explicit capability and privacy controls.

Measure pure PHP, direct FFI, extension and both configured LaraBind backends for comparable tasks. Cover no-op, scalar, record, large buffer, chained calls, callbacks and a real Laravel workload. Report p50, p95 and p99, throughput, RSS, allocation and copy counts, cold initialization, concurrency and long-lived worker behavior. Record hardware, runtimes, flags and sampling method. Select release budgets after establishing reproducible baselines and report regressions against them.

## Comparative workloads

Include standalone Rust and standalone Go as direct execution baselines. Include Laravel PHP calling equivalent Rust and Go HTTP services as separate end-to-end comparison baselines. Keep HTTP implementations isolated in the benchmark suite. They do not participate in LaraBind's invocation or deployment paths.

Use the same algorithms, deterministic inputs, output checksum and equivalent work per audited variant. Test both per-operation and batched cases, CPU-bound transforms, small calls, large data transfer, and mixed Laravel request workloads. For service baselines publish serialization, connection reuse, topology, process counts, timeout and resource limits. Include all processes in CPU and RSS totals. Keep direct function timing separate from end-to-end request timing. For streaming, record peak buffered bytes, time to first byte, sustained throughput and slow-client behavior. Record sample counts, warmups and run commands with raw results.

## Apple Silicon binary identity workload

With the Laravel application fixture built, run python3 tests/performance/calls.py and python3 tests/performance/compare.py. Both use a 64 KiB repeating binary pattern, 50 warmup samples and 1,000 measured samples. The first boots Laravel outside timing and checks generated debug application calls on both CLI backends. Each sample averages 16 calls. Runtime::profile optionally collects counts, failures, nesting and inclusive nanoseconds per PHP-initiated export ID for a closure. Profiles clear in finally and contain no arguments.

The second runner builds separate optimized Rust and Go programs. Standalone samples average 4,096 identity calls using the same owned buffer. HTTP samples measure a single sequential PHP cURL POST with a fresh connection to a dedicated loopback process and a five-second timeout. The service comparison lives only under tests/performance. Direct identities can reuse memory. The native boundary copies bytes and HTTP includes connection and serialization costs. The distributions measure different scopes and cannot establish a universal speedup.

See [generated calls](../tests/performance/apple-silicon.json) and [standalone and HTTP results](../tests/performance/comparison.json). Arrays report p50, p95 and p99 in nanoseconds. For repeat runs on this host, investigate generated p95 over 35 microseconds or throughput below 40,000 calls per second, approximately twice the slowest measured p95 and half the lowest throughput. These are provisional investigation thresholds. Remaining workload and resource measurements are described above.

### Direct and nested native calls

After the interop build, run `python3 tests/performance/directions.py --workers 1` and repeat with 4 workers. Each independent PHP CLI process uses one in-process runtime and checks each result. Paths start in PHP and include direct Rust and Go, Rust to Go, Go to Rust, and each native language calling back to PHP. Each path has 50 warmup batches and 1,000 measured batches of 16 calls. Output includes sorted per-call batch timings, process CPU time, callback totals, PHP peak memory increase and overall wall time per backend including startup. CPU and memory include harness work and sample storage. Worker counts measure concurrent application processes. They do not test sharing a PHP runtime across threads.

### C callback allocation and copy budget

Run `sh tests/abi/run.sh`. The test translation unit instruments malloc, calloc and explicit memcpy calls in adapters/php/host.c only. Measurement starts after registration with a reusable output slot and covers 1,024 callback invocations per payload. The C callback first writes the owned result, then the host copies it into the caller's output. Empty results require no payload allocation or copy. The 3-byte and 65,536-byte cases each required 2,048 allocations and 2,048 copies. Total copied bytes were 6,144 and 134,217,728 respectively. The fixture checks counts, live allocations and allocation failure cleanup. No counters are added to shipped code.

These totals exclude PHP runtime, Rust and Go allocators, ABI struct assignments and any implicit compiler copies. They measure cumulative payload traffic, not resident memory.

### Byte transformation

The same runners also invert each byte in the 64 KiB payload. The generated
calls check the output and unchanged caller buffer. Optimized standalone loops
reuse a buffer for 16 inversions, check one independent transform and require
an exact round trip. HTTP comparison processes check each response against the
PHP bytewise complement. The [sample run](../tests/performance/transform.json)
used the debug Laravel fixture during concurrent builds. Use it as a functional
record only. Identity thresholds do not apply to the transformation. Run again
on an idle host with matched release profiles before making speed claims.
