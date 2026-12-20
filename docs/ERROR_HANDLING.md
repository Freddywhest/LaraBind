# Error handling

Translate PHP exceptions, Rust `Result::Err` and Go `error` into a common structured error and re-express it in the calling language. Preserve a stable code, origin language and module, safe message, nested cause, trace ID, and source file, line and logical call frames when available and permitted. Distinguish application, conversion, loader, compatibility, context, cancellation and internal errors. Error records have explicit ownership and bounded size. Provide a minimal status when an error record cannot be allocated.

A Rust unwind-capable panic may be caught inside its shim. A Go panic may be recovered in the panicking goroutine by the owning adapter. PHP exceptions require adapter-level capture. Engine bailouts and reentry need dedicated lifecycle validation. No exception or unwind may cross the ABI.

Fatal runtime errors, aborts, invalid memory accesses and memory corruption can terminate the entire worker. Worker supervision handles replacement. Crash telemetry is best effort and must avoid payload dumps. Do not retry a partially executed call automatically. Framework queues apply their configured retry policy. [Rust FFI unwinding](https://doc.rust-lang.org/nomicon/ffi.html#ffi-and-unwinding).

## Generated error mapping

A public Rust function returning Result<T, E> or Go function returning (T, error) exposes its success type T. Result<(), E> and Go error-only returns use unit. The manifest includes fallible=true in the signature digest for those declarations. Infallible IDs are unchanged. A returned error produces execution failure with Rust RESULT_ERR or Go GO_ERROR and a fixed safe message. The wrappers discard application error contents at the boundary. Generated clients receive the normal binding failure for their language. Application-specific causes and cross-language traces remain open.

## PHP-visible call traces

NativeFailure from Runtime dispatch includes a random 32-character traceId per failed outer invocation, up to 32 logical export and callback frames by numeric ID, and up to eight PHP cause categories. The diagnostics exclude arguments, raw exception text, paths and object references. The trace state is removed in finally. The existing status, language, code and safe message envelope remains unchanged.

The host associates the last failed callback with a returning identical error envelope in that synchronous invocation. A new callback clears the previous candidate. Identical errors constructed independently inside native code cannot be distinguished by ABI v1. Native-only hops and original Rust and Go application causes are not inferred.

### Public callback codes

Supply a trusted static map such as `[OrderRejected::class => 'ORDER_REJECTED']`
as the named argument `causeCodes` to Runtime or Bundle::open. Laravel reads
`larabind.cause_codes` when constructing its runtime. Keys must use canonical
throwable class names. Matching is exact. A subclass without its own mapping
keeps the default category. Values are public ASCII identifiers matching
`[A-Z][A-Z0-9_]{0,47}`. Never derive them from requests or exception text.
Read NativeFailure::causes for the bounded categories. The ABI envelope and
native error codes stay unchanged.

### Native application codes

In project.json a maintainer can set `error_codes` to a map from a fully
qualified fallible Rust or Go export to its public error code. For example,
`{"rust:demo:checked":"NEGATIVE_AMOUNT"}` maps returned errors on that
export. The code starts with an uppercase ASCII letter and contains at most
48 uppercase letters, digits and underscores. Discovery rejects unknown
names and infallible exports. The manifest digest covers the mapping.
Changing a mapping requires a new generation and leaves signature IDs intact.

Each mapped export has one static failure category. No native error strings
are inspected. Panics, conversion failures and other exports retain their
existing behavior. Never place personal data or secret values in the mapping.

### Native path

With a current SDK, NativeFailure exposes dispatchPath, a bounded sequence
of numeric export IDs observed through the PHP host's module table. This
adds native hops to the PHP-visible diagnostics. The legacy frames and
causes keep their existing shapes.

### PHP exceptions at the ABI boundary

Catch a specific LaraBind exception first and keep NativeFailure as the
fallback. Status 1 maps to ArgumentFailure, 2 and 3 to CompatibilityFailure,
4 to ContextFailure, 5 and 6 to RegistrationFailure, 8 to InternalFailure
and 9 to HandleFailure. ExecutionFailure covers status 7. Its subclasses
CallbackFailure and PanicFailure represent PHP-origin errors and native
PANIC codes respectively. Treat these as classifications from provider
metadata. Reserve PANIC for unwind handling in your application code.
Unknown statuses retain NativeFailure. All subclasses preserve the same
public diagnostic fields and redaction policy.
