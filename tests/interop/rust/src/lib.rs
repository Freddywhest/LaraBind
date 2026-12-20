#![cfg_attr(feature = "split", allow(dead_code))]

use larabind_rust_adapter as pb;
use std::ffi::c_void;
use std::sync::atomic::{AtomicI64, Ordering};

struct Counter(i64);

static RUST_DROPS: AtomicI64 = AtomicI64::new(0);
static RUST_OBJECTS: pb::object_store::ObjectStore<Counter> = pb::object_store::ObjectStore::new(2, 1);
static WRONG_TYPE: pb::object_store::ObjectStore<Counter> = pb::object_store::ObjectStore::new(2, 2);

impl Drop for Counter {
    fn drop(&mut self) {
        RUST_DROPS.fetch_add(1, Ordering::Relaxed);
    }
}

fn token(value: &pb::Value) -> u64 {
    assert_eq!(value.tag, pb::HANDLE);
    unsafe { value.payload.handle }
}

fn emit_integer(call: &pb::Call<'_>, value: Result<i64, pb::Status>) -> pb::Status {
    value.map_or_else(|status| status, |value| unsafe { call.emit(&pb::Value::integer(value)) })
}

const PID: [u32; 2] = [pb::I64, pb::I64];
const TX: [u32; 2] = [pb::HANDLE, 4];
const HANDLE: [u32; 1] = [pb::HANDLE];
const BINARY: [u32; 1] = [pb::BYTES];

fn integer(value: &pb::Value) -> i64 {
    assert_eq!(value.tag, pb::I64);
    unsafe { value.payload.integer }
}

fn pid_matches(args: &[pb::Value]) -> bool {
    args.len() == 2 && args[1].tag == pb::I64
        && unsafe { args[1].payload.integer } == i64::from(std::process::id())
}

macro_rules! entry {
    ($name:ident, $op:expr) => {
        unsafe extern "C" fn $name(
            state: *mut c_void, engine: *mut pb::Engine, context: u64,
            args: *const pb::Value, count: usize, sink: *mut c_void, emit: pb::Emit, err: pb::Error,
        ) -> pb::Status {
            unsafe { pb::dispatch(state, engine, context, args, count, sink, emit, err, $op) }
        }
    };
}

entry!(leaf, |call, args| {
    if !pid_matches(args) {
        return pb::INVALID;
    }
    let Some(sum) = integer(&args[0]).checked_add(100) else {
        return pb::INVALID;
    };
    call.emit(&pb::Value::integer(sum))
});
entry!(to_go, |call, args| if pid_matches(args) { call.forward(20, args) } else { pb::INVALID });
entry!(to_php, |call, args| if pid_matches(args) { call.forward(1, args) } else { pb::INVALID });
entry!(nested_error, |call, args| if pid_matches(args) { call.forward(23, args) } else { pb::INVALID });
entry!(binary, |call, args| call.emit(&args[0]));
entry!(object_chain, |call, args| call.forward(26, args));
#[cfg(any(feature = "split", feature = "aggregate"))]
entry!(split_leaf, |call, args| {
    if !pid_matches(args) { return pb::INVALID; }
    let Some(value) = integer(&args[0]).checked_add(300) else { return pb::INVALID; };
    call.emit(&pb::Value::integer(value))
});
#[cfg(any(feature = "split", feature = "aggregate"))]
entry!(split_to_go, |call, args| if pid_matches(args) { call.forward(41, args) } else { pb::INVALID });
entry!(tx_write, |call, args| call.forward(77, args));
entry!(tx_independent, |call, args| call.forward(78, args));
entry!(store_new, |call, args| {
    match RUST_OBJECTS.insert(call, Counter(integer(&args[0]))) {
        Ok(token) => {
            let status = call.emit(&pb::Value::handle(token));
            if status != pb::OK { let _ = RUST_OBJECTS.release(call, token); }
            status
        }
        Err(status) => status,
    }
});
entry!(store_mutate, |call, args| emit_integer(call, RUST_OBJECTS.with(call, token(&args[0]), |value| {
    value.0 = value.0.saturating_add(1);
    value.0
})));
entry!(store_retain, |call, args| emit_integer(call, RUST_OBJECTS.retain(call, token(&args[0])).map(|()| 1)));
entry!(store_release, |call, args| emit_integer(call, RUST_OBJECTS.release(call, token(&args[0])).map(|()| 1)));
entry!(store_count, |call, _| emit_integer(call, Ok(RUST_OBJECTS.len() as i64)));
entry!(store_drops, |call, _| emit_integer(call, Ok(RUST_DROPS.load(Ordering::Relaxed))));
entry!(store_wrong_type, |call, args| emit_integer(call, WRONG_TYPE.with(call, token(&args[0]), |value| value.0)));
entry!(store_forward_go, |call, args| call.forward(111, args));
entry!(store_fail_after_new, |call, _| {
    match RUST_OBJECTS.insert(call, Counter(0)) {
        Ok(_) => pb::EXECUTION_FAILED,
        Err(status) => status,
    }
});
static READERS: pb::object_store::ObjectStore<std::io::Take<std::io::Repeat>> =
    pb::object_store::ObjectStore::new(2, 3);
entry!(reader_open, |call, args| {
    use std::io::Read;
    let Ok(size) = u64::try_from(integer(&args[0])) else { return pb::INVALID };
    match READERS.insert(call, std::io::repeat(0xab).take(size)) {
        Ok(token) => {
            let status = call.emit(&pb::Value::handle(token));
            if status != pb::OK { let _ = READERS.release(call, token); }
            status
        }
        Err(status) => status,
    }
});
entry!(reader_pull, |call, args| {
    match READERS.with(call, token(&args[0]), pb::stream::pull) {
        Ok(Ok(frame)) => call.emit_scalar(&pb::binding::Scalar::Bytes(frame)),
        Ok(Err(_)) => pb::EXECUTION_FAILED,
        Err(status) => status,
    }
});
entry!(reader_close, |call, args| emit_integer(call, READERS.release(call, token(&args[0])).map(|()| 1)));
entry!(reader_count, |call, _| emit_integer(call, Ok(READERS.len() as i64)));
entry!(reader_go, |call, args| call.forward(211, args));
entry!(reader_php, |call, args| call.forward(221, args));
entry!(panic_probe, |_, _| panic!("fixture panic"));

#[unsafe(no_mangle)]
unsafe extern "C" fn polybind_register_v1(engine: *mut pb::Engine, api: *const pb::Api) -> pb::Status {
    let export = |id, name: &'static [u8], tags: &'static [u32], result, entry| pb::Export {
        id, name: pb::Span::borrowed(name), tags: tags.as_ptr(), count: tags.len(),
        result, reserved: 0, entry,
    };
    #[cfg(any(feature = "split", feature = "aggregate"))]
    let secondary = [
        export(30, b"rust.split_leaf", &PID, pb::I64, split_leaf),
        export(31, b"rust.split_to_go", &PID, pb::I64, split_to_go),
    ];
    #[cfg(not(feature = "split"))]
    let primary = [
        export(200, b"rust.reader.open", &[pb::I64], pb::HANDLE, reader_open),
        export(201, b"rust.reader.pull", &HANDLE, pb::BYTES, reader_pull),
        export(202, b"rust.reader.close", &HANDLE, pb::I64, reader_close),
        export(203, b"rust.reader.count", &[], pb::I64, reader_count),
        export(204, b"rust.reader.go", &HANDLE, pb::BYTES, reader_go),
        export(205, b"rust.reader.php", &HANDLE, pb::BYTES, reader_php),
        export(10, b"rust.leaf", &PID, pb::I64, leaf),
        export(11, b"rust.to_go", &PID, pb::I64, to_go),
        export(12, b"rust.to_php", &PID, pb::I64, to_php),
        export(13, b"rust.nested_error", &PID, pb::I64, nested_error),
        export(14, b"rust.binary", &BINARY, pb::BYTES, binary),
        export(16, b"rust.object_chain", &HANDLE, pb::HANDLE, object_chain),
        export(17, b"rust.tx_write", &TX, 1, tx_write),
        export(18, b"rust.tx_independent", &TX, 1, tx_independent),
        export(15, b"rust.panic", &[], pb::I64, panic_probe),
        export(100, b"rust.store.new", &[pb::I64], pb::HANDLE, store_new),
        export(101, b"rust.store.mutate", &HANDLE, pb::I64, store_mutate),
        export(102, b"rust.store.retain", &HANDLE, pb::I64, store_retain),
        export(103, b"rust.store.release", &HANDLE, pb::I64, store_release),
        export(104, b"rust.store.count", &[], pb::I64, store_count),
        export(105, b"rust.store.drops", &[], pb::I64, store_drops),
        export(106, b"rust.store.wrong_type", &HANDLE, pb::I64, store_wrong_type),
        export(107, b"rust.store.forward_go", &HANDLE, pb::I64, store_forward_go),
        export(108, b"rust.store.fail_after_new", &[], pb::I64, store_fail_after_new),
    ];
    #[cfg(feature = "split")]
    let exports = secondary;
    #[cfg(all(not(feature = "split"), not(feature = "aggregate")))]
    let exports = primary;
    #[cfg(all(not(feature = "split"), feature = "aggregate"))]
    let exports: Vec<_> = primary.into_iter().chain(secondary).collect();
    unsafe { pb::register(engine, api, &exports) }
}
