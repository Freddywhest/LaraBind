#include "_cgo_export.h"
#include "larabind_go.h"

static pb_status slug(void *state, pb_engine *engine, uint64_t context,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error failure) {
    (void)state;
    (void)engine;
    (void)context;
    return framework_slug((pb_value *)args, count, sink, emit, failure);
}

pb_status polybind_register_v1(pb_engine *engine, const pb_module_api *api) {
    static const uint32_t tags[] = {PB_TEXT, PB_I64};
    static const char name[] = "laravel.go.slug";
    const pb_export export = {60, {(const uint8_t *)name, sizeof(name) - 1}, tags, 2, PB_TEXT, 0, slug};
    return pb_go_register(engine, api, &export, 1);
}
