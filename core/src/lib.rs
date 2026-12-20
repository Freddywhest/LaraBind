//! Framework-independent implementation of the experimental LaraBind C ABI.
#![deny(unsafe_op_in_unsafe_fn)]

use std::collections::{HashMap, HashSet};
use std::ffi::c_void;
use std::ptr;
use std::slice;
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};
use std::thread::{self, ThreadId};

const ABI_MAJOR: u32 = 1;
const ABI_MINOR: u32 = 2;
const LIMIT: usize = 16 * 1024 * 1024;
const MAX_ARGS: usize = 256;
const MAX_EXPORTS: usize = 4096;
const MAX_DEPTH: usize = 64;
const MAX_HANDLES: usize = 4096;
static NEXT_HANDLE: AtomicU64 = AtomicU64::new(1);
static NEXT_CONTEXT: AtomicU64 = AtomicU64::new(1);

type Status = u32;
const OK: Status = 0;
const INVALID_ARGUMENT: Status = 1;
const INCOMPATIBLE_ABI: Status = 2;
const INVALID_CONTEXT: Status = 4;
const UNKNOWN_EXPORT: Status = 5;
const DUPLICATE_EXPORT: Status = 6;
const EXECUTION_FAILED: Status = 7;
const INTERNAL_ERROR: Status = 8;
const INVALID_HANDLE: Status = 9;

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Span {
    data: *const u8,
    len: usize,
}

impl Span {
    const fn from_bytes(bytes: &[u8]) -> Self {
        Self { data: bytes.as_ptr(), len: bytes.len() }
    }

    // Caller provides a live immutable range, including for callbacks.
    unsafe fn bytes<'a>(self) -> Result<&'a [u8], Status> {
        unsafe { foreign_slice(self.data, self.len, LIMIT) }
    }
}

#[repr(C)]
#[derive(Clone, Copy)]
union Payload {
    boolean: u64,
    handle: u64,
    integer: i64,
    floating: f64,
    span: Span,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Value {
    tag: u32,
    reserved: u32,
    payload: Payload,
}

#[derive(Debug, PartialEq)]
enum OwnedValue {
    Null,
    Bool(u64),
    Integer(i64),
    Float(f64),
    Handle(u64),
    Buffer { tag: u32, bytes: Vec<u8> },
}

impl OwnedValue {
    unsafe fn read(value: &Value) -> Result<Self, Status> {
        if value.reserved != 0 {
            return Err(INVALID_ARGUMENT);
        }
        unsafe {
            match value.tag {
                0 => Ok(Self::Null),
                1 if value.payload.boolean <= 1 => Ok(Self::Bool(value.payload.boolean)),
                2 => Ok(Self::Integer(value.payload.integer)),
                3 => Ok(Self::Float(value.payload.floating)),
                tag @ (4 | 5) => {
                    let bytes = value.payload.span.bytes()?;
                    if tag == 4 && str::from_utf8(bytes).is_err() {
                        return Err(INVALID_ARGUMENT);
                    }
                    Ok(Self::Buffer { tag, bytes: bytes.to_vec() })
                }
                6 => Ok(Self::Handle(value.payload.handle)),
                _ => Err(INVALID_ARGUMENT),
            }
        }
    }

    fn view(&self) -> Value {
        let (tag, payload) = match self {
            Self::Null => (0, Payload { boolean: 0 }),
            Self::Bool(value) => (1, Payload { boolean: *value }),
            Self::Integer(value) => (2, Payload { integer: *value }),
            Self::Float(value) => (3, Payload { floating: *value }),
            Self::Handle(value) => (6, Payload { handle: *value }),
            Self::Buffer { tag, bytes } => (*tag, Payload { span: Span::from_bytes(bytes) }),
        };
        Value { tag, reserved: 0, payload }
    }
}

type EmitValue = unsafe extern "C" fn(*mut c_void, *const Value) -> Status;
type EmitError = unsafe extern "C" fn(*mut c_void, Span, Span, Span) -> Status;
type Invoke = unsafe extern "C" fn(
    *mut c_void, *mut Engine, u64, *const Value, usize, *mut c_void,
    Option<EmitValue>, Option<EmitError>,
) -> Status;

#[repr(C)]
pub struct Export {
    id: u64,
    name: Span,
    arg_tags: *const u32,
    arg_count: usize,
    result_tag: u32,
    reserved: u32,
    invoke: Option<Invoke>,
}

#[repr(C)]
pub struct Module {
    abi_major: u32,
    abi_minor: u32,
    struct_size: u32,
    reserved: u32,
    state: *mut c_void,
    exports: *const Export,
    export_count: usize,
}

#[derive(Clone, Copy)]
struct ModuleState(*mut c_void);
// The core never dereferences this address. Invocation checks the engine
// owner thread before lending it back to the registering native adapter.
unsafe impl Send for ModuleState {}

struct Registered {
    name: Vec<u8>,
    tags: Vec<u32>,
    result_tag: u32,
    invoke: Invoke,
    module: ModuleState,
}

#[derive(Default)]
struct State {
    exports: HashMap<u64, Registered>,
    contexts: HashMap<u64, Context>,
}

#[derive(Default)]
struct Context {
    depth: usize,
    handles: HashMap<u64, Handle>,
}

struct Handle {
    owner: u32,
    kind: u32,
    references: u32,
    cleanup: Option<Cleanup>,
}

type HandleDrop = unsafe extern "C" fn(*mut c_void, u64);

struct Cleanup {
    callback: HandleDrop,
    store: ModuleState,
}

impl Cleanup {
    fn run(self, token: u64) {
        // C callers register only module-lifetime callbacks. The token has
        // already been invalidated and the engine mutex is not held.
        unsafe { (self.callback)(self.store.0, token) };
    }
}

impl Context {
    fn check_value(&self, value: &OwnedValue) -> Result<(), Status> {
        match value {
            OwnedValue::Handle(token) if !self.handles.contains_key(token) => Err(INVALID_HANDLE),
            _ => Ok(()),
        }
    }
}

pub struct Engine {
    owner: ThreadId,
    state: Mutex<State>,
}

// Raw pointers, except permitted empty ranges, must name aligned storage
// for the supplied range. These checks cannot prove allocation validity.
unsafe fn foreign_slice<'a, T>(p: *const T, count: usize, max: usize) -> Result<&'a [T], Status> {
    if count > max || count > isize::MAX as usize / size_of::<T>() {
        return Err(INVALID_ARGUMENT);
    }
    if count == 0 {
        return Ok(&[]);
    }
    if p.is_null() || !p.is_aligned() {
        return Err(INVALID_ARGUMENT);
    }
    Ok(unsafe { slice::from_raw_parts(p, count) })
}

unsafe fn engine_ref<'a>(engine: *mut Engine) -> Result<&'a Engine, Status> {
    if engine.is_null() || !engine.is_aligned() {
        return Err(INVALID_ARGUMENT);
    }
    let engine = unsafe { &*engine };
    if engine.owner != thread::current().id() {
        return Err(INVALID_CONTEXT);
    }
    Ok(engine)
}

fn compatible(major: u32, minor: u32) -> bool {
    major == ABI_MAJOR && minor <= ABI_MINOR
}

/// # Safety
/// A non-null output must point to writable, aligned pointer storage.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_engine_create(major: u32, minor: u32, out: *mut *mut Engine) -> Status {
    if out.is_null() || !out.is_aligned() {
        return INVALID_ARGUMENT;
    }
    unsafe { out.write(ptr::null_mut()) };
    if !compatible(major, minor) {
        return INCOMPATIBLE_ABI;
    }
    let engine = Box::new(Engine {
        owner: thread::current().id(),
        state: Mutex::new(State::default()),
    });
    unsafe { out.write(Box::into_raw(engine)) };
    OK
}

/// # Safety
/// A non-null engine must be live and no call may race destruction.
/// Close all contexts on the owner thread before destroying the engine.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_engine_destroy(engine: *mut Engine) {
    let Ok(reference) = (unsafe { engine_ref(engine) }) else { return };
    let Ok(state) = reference.state.lock() else { return };
    if !state.contexts.is_empty() {
        return;
    }
    drop(state);
    unsafe { drop(Box::from_raw(engine)) };
}

/// Compare a compact signature without invoking user code or lending registry data.
///
/// # Safety
/// The aligned engine must remain live. The caller lends count readable bytes
/// (alignment one) until return. No callbacks run while the registry is locked.
/// As for registration, module state stays on its owner thread. Lock poisoning
/// returns a status instead of unwinding through C.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_check_signature(
    engine: *mut Engine, id: u64, tags: *const u8, count: usize, result: u32,
) -> Status {
    let checked = (|| {
        let engine = unsafe { engine_ref(engine)? };
        let tags = unsafe { foreign_slice(tags, count, MAX_ARGS)? };
        let state = engine.state.lock().map_err(|_| INTERNAL_ERROR)?;
        let entry = state.exports.get(&id).ok_or(UNKNOWN_EXPORT)?;
        if (result != u32::MAX && entry.result_tag != result)
            || !tags.iter().copied().map(u32::from).eq(entry.tags.iter().copied())
        {
            return Err(INVALID_ARGUMENT);
        }
        Ok(())
    })();
    checked.map_or_else(|status| status, |()| OK)
}

/// # Safety
/// The engine and readable descriptor ranges must be live. The module
/// state and code must remain valid until after engine destruction.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_register_module(engine: *mut Engine, module: *const Module) -> Status {
    let result = (|| {
        let engine = unsafe { engine_ref(engine)? };
        // A short descriptor may contain only its first three fields.
        let header = unsafe { foreign_slice(module.cast::<u32>(), 3, 3)? };
        if !compatible(header[0], header[1]) || (header[2] as usize) < size_of::<Module>() {
            return Err(INCOMPATIBLE_ABI);
        }
        if !module.is_aligned() {
            return Err(INVALID_ARGUMENT);
        }
        let module = unsafe { &*module };
        if module.reserved != 0 {
            return Err(INVALID_ARGUMENT);
        }
        let exports = unsafe { foreign_slice(module.exports, module.export_count, MAX_EXPORTS)? };
        let mut pending = HashMap::new();
        let mut names = HashSet::new();
        for export in exports {
            if export.id == 0 || export.reserved != 0 || export.result_tag > if module.abi_minor == 0 { 5 } else { 6 } {
                return Err(INVALID_ARGUMENT);
            }
            let name = unsafe { export.name.bytes()? };
            if name.is_empty() || name.len() > 1024 || str::from_utf8(name).is_err() {
                return Err(INVALID_ARGUMENT);
            }
            let tags = unsafe { foreign_slice(export.arg_tags, export.arg_count, MAX_ARGS)? };
            if tags.iter().any(|tag| *tag > if module.abi_minor == 0 { 5 } else { 6 }) {
                return Err(INVALID_ARGUMENT);
            }
            if !names.insert(name) || pending.contains_key(&export.id) {
                return Err(DUPLICATE_EXPORT);
            }
            pending.insert(export.id, Registered {
                name: name.to_vec(),
                tags: tags.to_vec(),
                result_tag: export.result_tag,
                invoke: export.invoke.ok_or(INVALID_ARGUMENT)?,
                module: ModuleState(module.state),
            });
        }
        let mut state = engine.state.lock().map_err(|_| INTERNAL_ERROR)?;
        if !state.contexts.is_empty() {
            return Err(INVALID_CONTEXT);
        }
        if pending.keys().any(|id| state.exports.contains_key(id))
            || state.exports.values().any(|entry| names.contains(entry.name.as_slice()))
        {
            return Err(DUPLICATE_EXPORT);
        }
        state.exports.extend(pending);
        Ok(())
    })();
    result.map_or_else(|status| status, |()| OK)
}

/// # Safety
/// The engine must be live and the output must be valid writable storage.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_context_enter(engine: *mut Engine, out: *mut u64) -> Status {
    if out.is_null() || !out.is_aligned() {
        return INVALID_ARGUMENT;
    }
    unsafe { out.write(0) };
    let result = (|| {
        let engine = unsafe { engine_ref(engine)? };
        let mut state = engine.state.lock().map_err(|_| INTERNAL_ERROR)?;
        let id = NEXT_CONTEXT.try_update(Ordering::Relaxed, Ordering::Relaxed, |id| id.checked_add(1))
            .map_err(|_| INTERNAL_ERROR)?;
        state.contexts.insert(id, Context::default());
        unsafe { out.write(id) };
        Ok(())
    })();
    result.map_or_else(|status| status, |()| OK)
}

/// # Safety
/// The engine must be live. A busy or stale context is rejected.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_context_leave(engine: *mut Engine, context: u64) -> Status {
    let result = (|| {
        let engine = unsafe { engine_ref(engine)? };
        let mut state = engine.state.lock().map_err(|_| INTERNAL_ERROR)?;
        if state.contexts.get(&context).map(|scope| scope.depth) != Some(0) {
            return Err(INVALID_CONTEXT);
        }
        let scope = state.contexts.remove(&context).ok_or(INVALID_CONTEXT)?;
        drop(state);
        for (token, handle) in scope.handles {
            if let Some(cleanup) = handle.cleanup {
                cleanup.run(token);
            }
        }
        Ok(())
    })();
    result.map_or_else(|status| status, |()| OK)
}

/// # Safety
/// The engine must be live and token must point to writable aligned storage.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_handle_op(
    engine: *mut Engine, context: u64, operation: u32, owner: u32, kind: u32, token: *mut u64,
) -> Status {
    if token.is_null() || !token.is_aligned() || owner == 0 || kind == 0 || operation > 3 {
        return INVALID_ARGUMENT;
    }
    let result = (|| {
        let engine = unsafe { engine_ref(engine)? };
        let mut state = engine.state.lock().map_err(|_| INTERNAL_ERROR)?;
        let scope = state.contexts.get_mut(&context).ok_or(INVALID_CONTEXT)?;
        if operation == 0 {
            unsafe { token.write(0) };
            let id = allocate_handle(scope, owner, kind, None)?;
            unsafe { token.write(id) };
            return Ok(());
        }
        let id = unsafe { token.read() };
        let entry = scope.handles.get_mut(&id).ok_or(INVALID_HANDLE)?;
        if entry.owner != owner || entry.kind != kind {
            return Err(INVALID_HANDLE);
        }
        if operation == 2 {
            entry.references = entry.references.checked_add(1).ok_or(INVALID_HANDLE)?;
        } else if operation == 3 {
            entry.references -= 1;
            if entry.references == 0 {
                let entry = scope.handles.remove(&id).ok_or(INVALID_HANDLE)?;
                unsafe { token.write(0) };
                drop(state);
                if let Some(cleanup) = entry.cleanup {
                    cleanup.run(id);
                }
            }
        }
        Ok(())
    })();
    result.map_or_else(|status| status, |()| OK)
}

fn allocate_handle(
    scope: &mut Context, owner: u32, kind: u32, cleanup: Option<Cleanup>,
) -> Result<u64, Status> {
    if scope.handles.len() >= MAX_HANDLES {
        return Err(INVALID_HANDLE);
    }
    let id = NEXT_HANDLE.try_update(Ordering::Relaxed, Ordering::Relaxed, |id| {
        id.checked_add(1).filter(|next| *next <= i64::MAX as u64)
    }).map_err(|_| INTERNAL_ERROR)?;
    scope.handles.insert(id, Handle { owner, kind, references: 1, cleanup });
    Ok(id)
}

/// # Safety
/// The engine and token storage must be live. The callback and its store
/// identity must remain valid until final release or scope teardown.
/// The callback is owner-thread synchronous and must neither unwind nor reenter.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_handle_new_owned(
    engine: *mut Engine, context: u64, owner: u32, kind: u32, callback: Option<HandleDrop>,
    store: *mut c_void, token: *mut u64,
) -> Status {
    if token.is_null() || !token.is_aligned() {
        return INVALID_ARGUMENT;
    }
    unsafe { token.write(0) };
    let result = (|| {
        let callback = callback.ok_or(INVALID_ARGUMENT)?;
        if owner == 0 || kind == 0 {
            return Err(INVALID_ARGUMENT);
        }
        let engine = unsafe { engine_ref(engine)? };
        let mut state = engine.state.lock().map_err(|_| INTERNAL_ERROR)?;
        let scope = state.contexts.get_mut(&context).ok_or(INVALID_CONTEXT)?;
        let id = allocate_handle(scope, owner, kind, Some(Cleanup {
            callback,
            store: ModuleState(store),
        }))?;
        unsafe { token.write(id) };
        Ok(())
    })();
    result.map_or_else(|status| status, |()| OK)
}

#[derive(Default)]
struct Capture {
    value: Option<OwnedValue>,
    error: Option<[Vec<u8>; 3]>,
    invalid: bool,
}

unsafe extern "C" fn capture_value(sink: *mut c_void, value: *const Value) -> Status {
    // Only a synchronous module callback can receive this engine-owned sink.
    let capture = unsafe { &mut *sink.cast::<Capture>() };
    if capture.value.is_some() || capture.error.is_some() || value.is_null() || !value.is_aligned() {
        capture.invalid = true;
        return INVALID_ARGUMENT;
    }
    match unsafe { OwnedValue::read(&*value) } {
        Ok(value) => {
            capture.value = Some(value);
            OK
        }
        Err(status) => {
            capture.invalid = true;
            status
        }
    }
}

unsafe extern "C" fn capture_error(sink: *mut c_void, language: Span, code: Span, message: Span) -> Status {
    let capture = unsafe { &mut *sink.cast::<Capture>() };
    let result = (|| {
        if capture.value.is_some() || capture.error.is_some() {
            return Err(INVALID_ARGUMENT);
        }
        let read = |span: Span| -> Result<Vec<u8>, Status> {
            let bytes = unsafe { span.bytes()? };
            str::from_utf8(bytes).map_err(|_| INVALID_ARGUMENT)?;
            Ok(bytes.to_vec())
        };
        capture.error = Some([read(language)?, read(code)?, read(message)?]);
        Ok(())
    })();
    if result.is_err() {
        capture.invalid = true;
    }
    result.map_or_else(|status| status, |()| OK)
}

/// # Safety
/// The engine, argument ranges and callback state must be live. Callbacks
/// must be synchronous, use the supplied sink, and never unwind into Rust.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn pb_invoke(
    engine: *mut Engine, context: u64, id: u64, args: *const Value, arg_count: usize,
    sink: *mut c_void, emit_value: Option<EmitValue>, emit_error: Option<EmitError>,
) -> Status {
    let result = (|| {
        let reference = unsafe { engine_ref(engine)? };
        let emit_value = emit_value.ok_or(INVALID_ARGUMENT)?;
        let args = unsafe { foreign_slice(args, arg_count, MAX_ARGS)? };
        let (invoke, module, expected, inputs) = {
            let mut state = reference.state.lock().map_err(|_| INTERNAL_ERROR)?;
            let scope = state.contexts.get(&context).ok_or(INVALID_CONTEXT)?;
            let depth = scope.depth;
            if depth >= MAX_DEPTH {
                return Err(INVALID_CONTEXT);
            }
            let export = state.exports.get(&id).ok_or(UNKNOWN_EXPORT)?;
            if args.len() != export.tags.len() || args.iter().zip(&export.tags).any(|(value, tag)| value.tag != *tag) {
                return Err(INVALID_ARGUMENT);
            }
            let inputs: Vec<_> = args.iter().map(|value| unsafe { OwnedValue::read(value) }).collect::<Result<_, _>>()?;
            for value in &inputs {
                scope.check_value(value)?;
            }
            let entry = (export.invoke, export.module, export.result_tag, inputs);
            state.contexts.get_mut(&context).ok_or(INVALID_CONTEXT)?.depth += 1;
            entry
        };
        let views: Vec<_> = inputs.iter().map(OwnedValue::view).collect();
        let mut captured = Capture::default();
        let status = unsafe {
            invoke(module.0, engine, context, views.as_ptr(), views.len(),
                ptr::from_mut(&mut captured).cast(), Some(capture_value), Some(capture_error))
        };
        // Retain the active context while the caller's output sink runs.
        let emitted = if captured.invalid {
            INVALID_ARGUMENT
        } else if status == OK {
            match captured.value.as_ref().map(OwnedValue::view) {
                Some(value) if value.tag == expected => {
                    let valid = (|| {
                        let state = reference.state.lock().map_err(|_| INTERNAL_ERROR)?;
                        state.contexts.get(&context).ok_or(INVALID_CONTEXT)?
                            .check_value(captured.value.as_ref().ok_or(INVALID_ARGUMENT)?)
                    })();
                    match valid {
                        Ok(()) => unsafe { emit_value(sink, &value) },
                        Err(status) => status,
                    }
                }
                _ => INVALID_ARGUMENT,
            }
        } else if captured.value.is_some() {
            INVALID_ARGUMENT
        } else {
            if let (Some(emit), Some([language, code, message])) = (emit_error, captured.error.as_ref()) {
                let reported = unsafe {
                    emit(sink, Span::from_bytes(language), Span::from_bytes(code), Span::from_bytes(message))
                };
                if reported != OK {
                    return finish_invocation(reference, context, reported);
                }
            }
            if status <= INVALID_HANDLE { status } else { EXECUTION_FAILED }
        };
        finish_invocation(reference, context, emitted)
    })();
    result.unwrap_or_else(|status| status)
}

fn finish_invocation(engine: &Engine, context: u64, status: Status) -> Result<Status, Status> {
    let mut state = engine.state.lock().map_err(|_| INTERNAL_ERROR)?;
    let scope = state.contexts.get_mut(&context).ok_or(INVALID_CONTEXT)?;
    scope.depth -= 1;
    Ok(status)
}
