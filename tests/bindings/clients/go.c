#include "_cgo_export.h"
#include "larabind_go.h"

static pb_status call_probe(void *state, pb_engine *engine, uint64_t scope,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error failure) {
    (void)args;
    (void)count;
    return pb_client_probe(state, engine, scope, sink, emit, failure);
}

pb_status polybind_register_v1(pb_engine *engine, const pb_module_api *api) {
    static const char name[] = "fixture:go:typed_imports";
    const pb_export exports[] = {
        {901, {(const uint8_t *)name, sizeof(name) - 1}, NULL, 0, PB_I64, 0, call_probe},
    };
    return pb_go_register(engine, api, exports, 1);
}
