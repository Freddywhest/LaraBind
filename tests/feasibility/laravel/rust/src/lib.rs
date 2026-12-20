use laravel::str::Str;
use larabind_rust_adapter as pb;
use std::ffi::c_void;

const TEXT: u32 = 4;
const TAGS: [u32; 2] = [TEXT, pb::I64];

unsafe extern "C" fn slug(
    state: *mut c_void, engine: *mut pb::Engine, context: u64, args: *const pb::Value,
    count: usize, sink: *mut c_void, emit: pb::Emit, error: pb::Error,
) -> pb::Status {
    unsafe {
        pb::dispatch(state, engine, context, args, count, sink, emit, error, |call, args| {
            if args.len() != 2 || args[1].payload.integer != i64::from(std::process::id()) {
                return pb::INVALID;
            }
            let span = args[0].payload.span;
            let bytes = if span.len == 0 { &[] } else { std::slice::from_raw_parts(span.data, span.len) };
            let Ok(input) = str::from_utf8(bytes) else { return pb::INVALID };
            let slug = input.slug();
            call.emit(&pb::Value {
                tag: TEXT, reserved: 0, payload: pb::Payload { span: pb::Span::borrowed(slug.as_bytes()) },
            })
        })
    }
}

/// # Safety
/// Called by the LaraBind host with a live engine and registration table.
#[unsafe(no_mangle)]
unsafe extern "C" fn polybind_register_v1(engine: *mut pb::Engine, api: *const pb::Api) -> pb::Status {
    let exports = [pb::Export {
        id: 50, name: pb::Span::borrowed(b"laravel.rust.slug"), tags: TAGS.as_ptr(),
        count: TAGS.len(), result: TEXT, reserved: 0, entry: slug,
    }];
    unsafe { pb::register(engine, api, &exports) }
}
