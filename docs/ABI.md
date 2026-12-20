# Native ABI

LaraBind uses a versioned C-compatible ABI using generated language shims, a small bootstrap symbol set and a function table. Use fixed-width integers and explicit representation for public structs. Size, alignment, calling convention and field offsets are target-specific conformance checks. ABI types exclude Zend internals, Go headers, Rust-native layouts and language exceptions.

The prototype header is [include/larabind.h](../include/larabind.h). Outputs use synchronous copy-on-emit semantics. The C-to-Rust fixture covers initial version negotiation, synchronous ownership, nested invocation and structured errors. ABI 1.1 adds request-scoped object tokens and owner operations. ABI 1.2 adds native-owner cleanup callbacks on final release or scope teardown.

## Proposed operations

| Operation | Contract |
| --- | --- |
| Negotiate | Exchange ABI/version, table size, target and capabilities. Fail before publishing modules on incompatibility. |
| Register | Verify module identity, signature hashes, unique export IDs and generation. Publish only on full success. |
| Enter or leave context | Bind a scoped invocation to its host and runtime owner. Invalidate request-local resources when closed. |
| Invoke | Accept registered function identity, context and typed arguments. Return a status plus initialized success output or owned error, with mutually exclusive results. |
| Retain or release | Manage explicitly shareable resources using their recorded ownership and lifetime rules. |
| Shutdown | Reject new calls, drain existing work and release core-owned state before process exit. |

Use an ABI major for breaking changes. Compatible additions use feature bits and append-only tables guarded by size/version checks. Validate known fields before reading optional trailing fields. Include an ABI hash or schema digest in the manifest for exact binding compatibility.

Each exported Go or Rust shim catches recoverable language failures locally. PHP exceptions and engine bailouts require separately validated handling in the PHP adapter. Raw language exceptions and panic unwinding cannot cross the ABI. Check nullability, alignment, lengths, overflow, tag values and configured limits. Those checks cannot establish that arbitrary in-process pointers refer to live memory. Trusted adapters must uphold the pointer contract.

Stream and iterator handles require a separately negotiated capability and an explicit ownership and terminal-status contract. See [Streaming](STREAMING.md).

### Optional provider query

Call
`pb_check_signature(engine, id, tags, count, result)` or the owner-thread
`pb_host_check_signature` wrapper. Supply one byte per argument, up to 256,
and a result tag or UINT32_MAX to ignore the result. A null tag pointer
requires zero count. The comparison returns PB_OK, PB_UNKNOWN_EXPORT for
an absent ID or PB_INVALID_ARGUMENT for a mismatch. No callback runs.
