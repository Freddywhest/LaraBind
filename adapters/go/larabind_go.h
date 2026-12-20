#ifndef LARABIND_GO_H
#define LARABIND_GO_H
#include "larabind_module.h"

/* The cgo shim never stores Go pointers in the registry. Its descriptor
 * arrays have C storage and the core copies them before registration returns. */
static inline pb_status pb_go_register(
    pb_engine *engine, const pb_module_api *api, const pb_export *exports, size_t count
) {
    if (api == NULL || api->abi_major != PB_ABI_MAJOR || api->abi_minor < PB_ABI_MINOR
        || api->struct_size < sizeof(*api)) {
        return PB_INCOMPATIBLE_ABI;
    }
    pb_module module = {PB_ABI_MAJOR, PB_ABI_MINOR, sizeof(module), 0, (void *)api, exports, count};
    return api->register_module(engine, &module);
}

static inline pb_status pb_go_forward(
    void *state, pb_engine *engine, uint64_t context, uint64_t id,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error err
) {
    const pb_module_api *api = state;
    return api->invoke(engine, context, id, args, count, sink, emit, err);
}

static inline int64_t pb_go_read_i64(const pb_value *value) {
    return value->payload.integer;
}

static inline pb_status pb_go_emit_i64(void *sink, pb_emit_value emit, int64_t number) {
    pb_value value = {.tag = PB_I64, .payload.integer = number};
    return emit(sink, &value);
}

static inline pb_status pb_go_emit_value(void *sink, pb_emit_value emit, const pb_value *value) {
    return emit(sink, value);
}

static inline uint64_t pb_go_read_handle(const pb_value *value) {
    return value->payload.handle;
}

/* A synchronous sink copies this pointer-free Go slice before cgo returns. */
static inline pb_status pb_go_emit_bytes(void *sink, pb_emit_value emit, const uint8_t *bytes, size_t len) {
    pb_value value = {.tag = PB_BYTES, .payload.span = {bytes, len}};
    return emit(sink, &value);
}

static inline pb_status pb_go_emit_handle(void *sink, pb_emit_value emit, uint64_t token) {
    pb_value value = {.tag = PB_HANDLE, .payload.handle = token};
    return emit(sink, &value);
}

static inline pb_status pb_go_handle_op(
    void *state, pb_engine *engine, uint64_t context, uint32_t operation,
    uint32_t owner, uint32_t type, uint64_t *token
) {
    const pb_module_api *api = state;
    return api->handle_op(engine, context, operation, owner, type, token);
}

static inline pb_status pb_go_handle_new_owned(
    void *state, pb_engine *engine, uint64_t context,
    uint32_t owner, uint32_t type, pb_handle_drop drop, uint64_t *token
) {
    const pb_module_api *api = state;
    return api->handle_new_owned(engine, context, owner, type, drop, NULL, token);
}

static inline pb_status pb_go_panic(void *sink, pb_emit_error emit) {
    const pb_span lang = {(const uint8_t *)"go", 2};
    const pb_span code = {(const uint8_t *)"PANIC", 5};
    const pb_span msg = {(const uint8_t *)"Go export panicked", 18};
    (void)emit(sink, lang, code, msg);
    return PB_EXECUTION_FAILED;
}

#endif
