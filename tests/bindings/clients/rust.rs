use larabind_rust_adapter as pb;
use std::ffi::c_void;

#[allow(dead_code)]
mod imports {
    include!("imports.rs");
}

unsafe extern "C" fn probe(
    state: *mut c_void, engine: *mut pb::Engine, scope: u64, args: *const pb::Value,
    count: usize, sink: *mut c_void, emit: pb::Emit, error: pb::Error,
) -> pb::Status {
    unsafe {
        pb::dispatch(state, engine, scope, args, count, sink, emit, error, |call, _| {
            let budget = |bytes| pb::stream::Budget { bytes, items: 3, deadline: None };
            let mut frames = Vec::new();
            if imports::stream_items(call, budget(6), |data| {
                frames.push(data.to_vec());
                Ok(())
            }).is_err() || frames != [b"".to_vec(), b"a\0b".to_vec(), b"end".to_vec()]
                || imports::stream_items(call, budget(5), |_| Ok(())).is_ok()
                || imports::stream_items(call, budget(6), |_| Err(pb::binding::BindingError::unexpected())).is_ok()
            {
                return pb::EXECUTION_FAILED;
            }
            match imports::php_Demo_Fails(call) {
                Err(err) if err.status == 7 && err.language == "php" && err.code == "CALLBACK_EXCEPTION" => {}
                _ => return pb::EXECUTION_FAILED,
            }
            if imports::php_math_service::instance(call, 2) != Ok(42)
                || imports::php_Demo_MathService_Optional(call, Some(i64::MIN)) != Ok(Some(i64::MIN))
                || imports::go_app::reverse(call, vec![i64::MAX, -1])
                    != Ok(vec![-1, i64::MAX])
            {
                return pb::EXECUTION_FAILED;
            }
            let pairs = std::collections::BTreeMap::from([("é".to_owned(), "a\0b".to_owned()), ("01".to_owned(), "z".to_owned())]);
            if imports::php_Demo_TextMap(call, pairs.clone()) != Ok(pairs.clone())
                || imports::go_larabind_local_binding_fixture_app_TextMap(call, pairs.clone()) != Ok(pairs) {
                return pb::EXECUTION_FAILED;
            }
            for value in [None, Some(String::new()), Some("café\0text".to_owned())] {
                if imports::php_Demo_MaybeText(call, value.clone()) != Ok(value.clone())
                    || imports::go_larabind_local_binding_fixture_app_MaybeText(call, value.clone()) != Ok(value)
                {
                    return pb::EXECUTION_FAILED;
                }
            }
            let text = vec!["".into(), "café".into(), "a\0b".into()];
            if imports::php_Demo_TextList(call, text.clone()) != Ok(text.clone())
                || imports::go_larabind_local_binding_fixture_app_TextList(call, text.clone()) != Ok(text)
            {
                return pb::EXECUTION_FAILED;
            }
            let result = imports::php_Demo_Decorate(call, "fixture".into()).and_then(|text| {
                imports::go_larabind_local_binding_fixture_app_Decorate(call, text)
            });
            match result {
                Ok(text) => call.emit_scalar(&pb::binding::Scalar::Text(text)),
                Err(error) => call.emit_binding_error(&error),
            }
        })
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn polybind_register_v1(engine: *mut pb::Engine, api: *const pb::Api) -> pb::Status {
    let entries = [pb::Export {
        id: 902, name: pb::Span::borrowed(b"fixture:rust:typed_imports"),
        tags: std::ptr::null(), count: 0, result: 4, reserved: 0, entry: probe,
    }];
    unsafe { pb::register(engine, api, &entries) }
}
