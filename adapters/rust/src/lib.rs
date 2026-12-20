//! Thin Rust wrapper for the versioned LaraBind module table.
#![deny(unsafe_op_in_unsafe_fn)]

pub mod object_store;
pub mod binding;
pub mod parallel;
pub mod stream;

pub use binding::Timestamp;

use std::ffi::c_void;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::ptr;

pub type Status = u32;
pub const OK: Status = 0;
pub const INVALID: Status = 1;
pub const ABI_MISMATCH: Status = 2;
pub const EXECUTION_FAILED: Status = 7;
pub const INVALID_HANDLE: Status = 9;
pub const I64: u32 = 2;
pub const BYTES: u32 = 5;
pub const HANDLE: u32 = 6;

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Span {
    pub data: *const u8,
    pub len: usize,
}

impl Span {
    pub fn borrowed(bytes: &[u8]) -> Self {
        Self { data: bytes.as_ptr(), len: bytes.len() }
    }
}

#[repr(C)]
pub union Payload {
    pub integer: i64,
    pub boolean: u64,
    pub handle: u64,
    pub floating: f64,
    pub span: Span,
}

#[repr(C)]
pub struct Value {
    pub tag: u32,
    pub reserved: u32,
    pub payload: Payload,
}

impl Value {
    pub fn handle(token: u64) -> Self {
        Self { tag: HANDLE, reserved: 0, payload: Payload { handle: token } }
    }

    pub fn integer(value: i64) -> Self {
        Self { tag: I64, reserved: 0, payload: Payload { integer: value } }
    }
}

pub type Engine = c_void;
pub type Emit = unsafe extern "C" fn(*mut c_void, *const Value) -> Status;
pub type Error = unsafe extern "C" fn(*mut c_void, Span, Span, Span) -> Status;
pub type Entry = unsafe extern "C" fn(
    *mut c_void, *mut Engine, u64, *const Value, usize, *mut c_void, Emit, Error,
) -> Status;

#[repr(C)]
pub struct Export {
    pub id: u64,
    pub name: Span,
    pub tags: *const u32,
    pub count: usize,
    pub result: u32,
    pub reserved: u32,
    pub entry: Entry,
}

#[repr(C)]
struct Module {
    major: u32,
    minor: u32,
    size: u32,
    reserved: u32,
    state: *mut c_void,
    exports: *const Export,
    count: usize,
}

#[repr(C)]
pub struct Api {
    major: u32,
    minor: u32,
    size: usize,
    register: unsafe extern "C" fn(*mut Engine, *const Module) -> Status,
    invoke: unsafe extern "C" fn(
        *mut Engine, u64, u64, *const Value, usize, *mut c_void, Emit, Error,
    ) -> Status,
    handle_op: unsafe extern "C" fn(*mut Engine, u64, u32, u32, u32, *mut u64) -> Status,
    handle_new_owned: unsafe extern "C" fn(
        *mut Engine, u64, u32, u32, unsafe extern "C" fn(*mut c_void, u64), *mut c_void, *mut u64,
    ) -> Status,
}

/// # Safety
/// The header of api must be readable. The engine and accepted API table must
/// remain live and the supplied native callback code must remain loaded.
pub unsafe fn register(engine: *mut Engine, api: *const Api, exports: &[Export]) -> Status {
    if api.is_null() || !api.is_aligned() {
        return ABI_MISMATCH;
    }
    let header = unsafe { ptr::read(api.cast::<Header>()) };
    if header.major != 1 || header.minor < 2 || header.size < size_of::<Api>() {
        return ABI_MISMATCH;
    }
    let module = Module {
        major: 1, minor: 2, size: size_of::<Module>() as u32, reserved: 0,
        state: api.cast_mut().cast(), exports: exports.as_ptr(), count: exports.len(),
    };
    unsafe { ((*api).register)(engine, &module) }
}

#[repr(C)]
struct Header {
    major: u32,
    minor: u32,
    size: usize,
}

pub struct Call<'a> {
    api: &'a Api,
    engine: *mut Engine,
    context: u64,
    sink: *mut c_void,
    emit: Emit,
    error: Error,
}

impl Call<'_> {
    /// # Safety
    /// The tag and active union field must agree. Any payload span must
    /// remain valid and immutable until the synchronous emitter returns.
    pub unsafe fn emit(&self, value: &Value) -> Status {
        unsafe { (self.emit)(self.sink, value) }
    }

    /// # Safety
    /// Every argument must have a valid active field and borrowed storage
    /// for the duration of the nested invocation.
    pub unsafe fn forward(&self, id: u64, args: &[Value]) -> Status {
        unsafe { (self.api.invoke)(self.engine, self.context, id, args.as_ptr(),
            args.len(), self.sink, self.emit, self.error) }
    }
}

/// # Safety
/// Use only inside a synchronous callback from a registered module. The engine
/// owns all arguments and the sink. The operation must not retain them.
pub unsafe fn dispatch(
    state: *mut c_void, engine: *mut Engine, context: u64, args: *const Value, count: usize,
    sink: *mut c_void, emit: Emit, error: Error,
    operation: impl FnOnce(&Call<'_>, &[Value]) -> Status,
) -> Status {
    let args = if count == 0 { &[] } else { unsafe { std::slice::from_raw_parts(args, count) } };
    let call = Call { api: unsafe { &*state.cast::<Api>() }, engine, context, sink, emit, error };
    match catch_unwind(AssertUnwindSafe(|| operation(&call, args))) {
        Ok(status) => status,
        Err(_) => {
            unsafe {
                error(sink, Span::borrowed(b"rust"), Span::borrowed(b"PANIC"),
                    Span::borrowed(b"Rust export panicked"))
            };
            EXECUTION_FAILED
        }
    }
}
