# Memory management

Allocation and release use the same owning allocator or an explicit shared allocator contract. Proposed boundary representations include immutable borrowed slices valid until return, owned buffers carrying a release operation, and opaque handles for managed references. Deferred work receives owned data or an explicitly shareable resource. Each call documents whether transfer consumes the resource and who releases it on failure.

| Resource | Ownership and invalidation |
| --- | --- |
| Borrowed bytes | Caller retains allocation and freezes bytes for the synchronous call. Callee copies before escape. |
| Owned ABI buffer | Producer supplies matching release path. Receiver releases once after accepted transfer. Empty buffers have a defined representation. |
| Object handle | Owner runtime holds object. Registry checks type, runtime, generation and context before access. Retention extends lifetime only within allowed scope. |
| Callback | Owner stores callable. Trampoline checks lifetime and affinity. Release unregisters it after in-flight invocation rules are satisfied. |

Keep raw Zend values and Go garbage-collected objects inside the owning runtime. Use approved runtime handles or native-owned copies. Clear PHP request handles during teardown. Scope generation and slot reuse to reject stale handles. Synchronize retain, release and invalidation, and avoid holding registry locks while entering language code. Test partial construction, leaks, error cleanup and races.

Zero-copy is allowed for compatible memory with enforceable lifetime and access rules. Other transfers copy at the boundary. [Go cgo pointer rules](https://pkg.go.dev/cmd/cgo#hdr-Passing_pointers).

Files, stream handles, iterators and partial-write buffers obey the same owner and teardown rules. See [Streaming](STREAMING.md#backpressure-and-lifetime).

ABI 1.1 adds scoped retained handles. The registry stores metadata and the PHP adapter holds live PHP objects in its owner storage. ABI 1.2 adds owner-local Rust and Go stores with cleanup callbacks.

### Go native resource cleanup

Use Store.InsertOwned after creating the typed host token. On rejection, the caller still owns the resource. On success, the owner's ABI drop callback calls Delete. Delete immediately prevents new borrows and defers cleanup until an active With callback has returned or unwound. Cleanup runs once outside the table lock. Destructor panics are contained at the callback boundary. Perform any fallible flush explicitly before releasing a handle. The owner must still validate context, type and owner through the ABI before each borrow.
