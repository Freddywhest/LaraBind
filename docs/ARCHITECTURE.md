# Architecture

PHP owns HTTP ingress, boot, routing, middleware, container, request state and response emission in Laravel. Its generated wrappers delegate to the PHP extension or the PHP FFI backend. The Rust core coordinates module registration, version negotiation, dispatch, values, handles, errors, context lifetimes and instrumentation. Rust and Go adapters implement ABI entry points and generated reverse calls through the same registry. A PHP adapter exposes compatible PHP declarations through the owning execution context. All six directed pairs use this path.

```mermaid
flowchart LR
    L[Laravel PHP host] --> P[PHP adapter]
    P <--> B[PHP extension or FFI backend]
    B <--> C[Rust core and C ABI]
    C <--> R[Rust modules]
    C <--> G[Go modules]
```

The extension is the preferred production backend. FFI provides an alternative for compatible hosts and operations. Both use one ABI and explicit capability negotiation. A module may also embed the core outside Laravel through a host adapter. Host lifecycle, PHP bootstrapping from other executables and PHP execution modes depend on the adapter's supported matrix.

## Lifecycle

Build-time discovery emits a deterministic schema, adapters and compatibility manifest. Deployment stages verified immutable artifacts. Worker startup negotiates the ABI and initializes supported modules before registration becomes visible. Request entry creates a fresh context. Invocation resolves a registered signature and enters the owning runtime under its scope rules. Exit releases request-owned state and invalidates references. Worker replacement drains calls and loads the new generation in a fresh process. See [Runtime](RUNTIME.md).

## Repository layout

| Path | Responsibility |
| --- | --- |
| `core/` | Rust dispatch, ABI, values, memory, contexts and errors |
| `php-extension/`, `php-ffi/` | Zend integration and FFI backend |
| `adapters/{php,rust,go}/` | Language glue, export discovery and generated proxies |
| `integrations/laravel/` | Composer package, Laravel services and component wrappers |
| `tools/` | Binding generation, packaging and diagnostics |
| `tests/`, `examples/` | Benchmarks, conformance fixtures and sample applications |

## Application module packaging

Use one application shared library per enabled Rust or Go language by default. The Rust core remains framework-independent. Split builds are available for controlled comparisons.
