#include "larabind.h"

#include <assert.h>
#include <pthread.h>
#include <string.h>

static pb_span text(const char *value) {
    return (pb_span){(const uint8_t *)value, strlen(value)};
}

static pb_status copy_result(void *sink, const pb_value *value) {
    pb_value *result = sink;
    *result = *value;
    return PB_OK;
}

static pb_status copy_bytes(void *sink, const pb_value *value) {
    const uint8_t expected[] = {0x61, 0, 0xff};
    assert(value->tag == PB_BYTES);
    assert(value->payload.span.len == sizeof(expected));
    assert(memcmp(value->payload.span.data, expected, sizeof(expected)) == 0);
    *(int *)sink += 1;
    return PB_OK;
}

static pb_status record_error(void *sink, pb_span language, pb_span code, pb_span message) {
    assert(language.len == 4 && memcmp(language.data, "rust", 4) == 0);
    assert(code.len == 4 && memcmp(code.data, "TEST", 4) == 0);
    assert(message.len == 7 && memcmp(message.data, "fixture", 7) == 0);
    *(int *)sink += 1;
    return PB_OK;
}

static pb_status never_emit(void *sink, const pb_value *value) {
    (void)sink;
    (void)value;
    assert(!"failed invocation must not emit a value");
    return PB_INTERNAL_ERROR;
}

static pb_status inner(void *state, pb_engine *engine, pb_context_id context,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error error) {
    (void)state;
    (void)error;
    assert(count == 1 && args[0].tag == PB_I64);
    assert(pb_context_leave(engine, context) == PB_INVALID_CONTEXT);
    pb_value value = {.tag = PB_I64, .payload.integer = args[0].payload.integer + 2};
    return emit(sink, &value);
}

static pb_status nested(void *state, pb_engine *engine, pb_context_id context,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error error) {
    (void)state;
    pb_value value = {0};
    pb_status status = pb_invoke(engine, context, 1, args, count, &value, copy_result, NULL);
    return status == PB_OK ? emit(sink, &value) : error(sink, text("c"), text("NESTED"), text("nested"));
}

static pb_status transform(void *state, pb_engine *engine, pb_context_id context,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error error) {
    (void)state;
    (void)engine;
    (void)context;
    (void)error;
    assert(count == 1 && args[0].tag == PB_BYTES);
    uint8_t stack_bytes[3];
    assert(args[0].payload.span.len == sizeof(stack_bytes));
    memcpy(stack_bytes, args[0].payload.span.data, sizeof(stack_bytes));
    pb_value output = {.tag = PB_BYTES, .payload.span = {stack_bytes, sizeof(stack_bytes)}};
    pb_status status = emit(sink, &output);
    memset(stack_bytes, 0, sizeof(stack_bytes));
    return status;
}

static pb_status fail(void *state, pb_engine *engine, pb_context_id context,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error error) {
    (void)state;
    (void)engine;
    (void)context;
    (void)args;
    (void)count;
    (void)emit;
    assert(error(sink, text("rust"), text("TEST"), text("fixture")) == PB_OK);
    return PB_EXECUTION_FAILED;
}

static void drop_token(void *state, uint64_t token) {
    unsigned int *drops = state;
    assert(token != 0);
    ++*drops;
}

static void *try_wrong_thread(void *data) {
    pb_context_id context = 99;
    assert(pb_context_enter(data, &context) == PB_INVALID_CONTEXT);
    assert(context == 0);
    return NULL;
}

int main(void) {
    pb_engine *engine = NULL;
    assert(pb_engine_create(PB_ABI_MAJOR + 1, PB_ABI_MINOR, &engine) == PB_INCOMPATIBLE_ABI);
    assert(engine == NULL);
    assert(pb_engine_create(PB_ABI_MAJOR, PB_ABI_MINOR + 1, &engine) == PB_INCOMPATIBLE_ABI);
    assert(engine == NULL);
    assert(pb_engine_create(PB_ABI_MAJOR, PB_ABI_MINOR, NULL) == PB_INVALID_ARGUMENT);
    assert(pb_engine_create(PB_ABI_MAJOR, PB_ABI_MINOR, &engine) == PB_OK);

    pb_module short_module = {.abi_major = PB_ABI_MAJOR, .abi_minor = PB_ABI_MINOR, .struct_size = 12};
    assert(pb_register_module(engine, &short_module) == PB_INCOMPATIBLE_ABI);

    pb_value_tag integer = PB_I64;
    pb_value_tag bytes = PB_BYTES;
    pb_export exports[] = {
        {1, text("c.inner"), &integer, 1, PB_I64, 0, inner},
        {2, text("c.nested"), &integer, 1, PB_I64, 0, nested},
        {3, text("c.binary"), &bytes, 1, PB_BYTES, 0, transform},
        {4, text("c.fail"), NULL, 0, PB_NULL, 0, fail},
    };
    pb_module module = {PB_ABI_MAJOR, PB_ABI_MINOR, sizeof(module), 0, NULL, exports, 4};
    assert(pb_register_module(engine, &module) == PB_OK);
    assert(pb_register_module(engine, &module) == PB_DUPLICATE_EXPORT);
    uint8_t tag = PB_I64;
    assert(pb_check_signature(engine, 1, &tag, 1, PB_I64) == PB_OK);
    assert(pb_check_signature(engine, 4, NULL, 0, UINT32_MAX) == PB_OK);
    assert(pb_check_signature(engine, 5, NULL, 0, UINT32_MAX) == PB_UNKNOWN_EXPORT);
    assert(pb_check_signature(engine, 1, &tag, 1, PB_BYTES) == PB_INVALID_ARGUMENT);
    assert(pb_check_signature(engine, 3, &tag, 1, PB_BYTES) == PB_INVALID_ARGUMENT);
    assert(pb_check_signature(engine, 1, NULL, 1, PB_I64) == PB_INVALID_ARGUMENT);
    assert(pb_check_signature(engine, 1, &tag, 257, PB_I64) == PB_INVALID_ARGUMENT);
    integer = PB_NULL;
    memset(exports, 0, sizeof(exports));

    pb_context_id context = 0;
    assert(pb_context_enter(engine, &context) == PB_OK && context != 0);
    uint64_t object = 0;
    assert(pb_handle_op(engine, context, PB_HANDLE_NEW, 101, 1, &object) == PB_OK);
    assert(object != 0);
    assert(pb_handle_op(engine, context, PB_HANDLE_CHECK, 102, 1, &object) == PB_INVALID_HANDLE);
    assert(pb_handle_op(engine, context, PB_HANDLE_RETAIN, 101, 1, &object) == PB_OK);
    assert(pb_handle_op(engine, context, PB_HANDLE_RELEASE, 101, 1, &object) == PB_OK && object != 0);
    assert(pb_handle_op(engine, context, PB_HANDLE_RELEASE, 101, 1, &object) == PB_OK && object == 0);

    unsigned int owned_drops = 0;
    uint64_t owned = 0;
    assert(pb_handle_new_owned(engine, context, 201, 1, drop_token, &owned_drops, &owned) == PB_OK);
    assert(pb_handle_op(engine, context, PB_HANDLE_RETAIN, 201, 1, &owned) == PB_OK);
    assert(pb_handle_op(engine, context, PB_HANDLE_RELEASE, 201, 1, &owned) == PB_OK);
    assert(owned != 0 && owned_drops == 0);
    assert(pb_handle_op(engine, context, PB_HANDLE_RELEASE, 201, 1, &owned) == PB_OK);
    assert(owned == 0 && owned_drops == 1);
    assert(pb_handle_new_owned(engine, context, 201, 1, drop_token, &owned_drops, &owned) == PB_OK);
    assert(pb_handle_op(engine, context, PB_HANDLE_RETAIN, 201, 1, &owned) == PB_OK);

    pthread_t outsider;
    assert(pthread_create(&outsider, NULL, try_wrong_thread, engine) == 0);
    assert(pthread_join(outsider, NULL) == 0);

    pb_engine *other = NULL;
    pb_context_id other_context = 0;
    assert(pb_engine_create(PB_ABI_MAJOR, PB_ABI_MINOR, &other) == PB_OK);
    assert(pb_context_enter(other, &other_context) == PB_OK);
    assert(pb_context_leave(other, context) == PB_INVALID_CONTEXT);
    assert(pb_context_leave(other, other_context) == PB_OK);
    pb_engine_destroy(other);

    pb_value in = {.tag = PB_I64, .payload.integer = 40};
    pb_value out = {0};
    assert(pb_invoke(engine, context, 2, &in, 1, &out, copy_result, NULL) == PB_OK);
    assert(out.tag == PB_I64 && out.payload.integer == 42);

    in.reserved = 1;
    assert(pb_invoke(engine, context, 2, &in, 1, NULL, never_emit, NULL) == PB_INVALID_ARGUMENT);

    const uint8_t binary[] = {0x61, 0, 0xff};
    pb_value binary_arg = {.tag = PB_BYTES, .payload.span = {binary, sizeof(binary)}};
    pb_value invalid_span = {.tag = PB_BYTES, .payload.span = {NULL, 1}};
    assert(pb_invoke(engine, context, 3, &invalid_span, 1, NULL, never_emit, NULL) == PB_INVALID_ARGUMENT);
    invalid_span.payload.span.len = SIZE_MAX;
    assert(pb_invoke(engine, context, 3, &invalid_span, 1, NULL, never_emit, NULL) == PB_INVALID_ARGUMENT);
    assert(pb_invoke(engine, context, 2, NULL, SIZE_MAX, NULL, never_emit, NULL) == PB_INVALID_ARGUMENT);
    int observed = 0;
    assert(pb_invoke(engine, context, 3, &binary_arg, 1, &observed, copy_bytes, NULL) == PB_OK);
    assert(pb_invoke(engine, context, 4, NULL, 0, &observed, never_emit, record_error) == PB_EXECUTION_FAILED);
    assert(observed == 2);

    assert(pb_context_leave(engine, context) == PB_OK);
    assert(owned_drops == 2);
    assert(pb_context_leave(engine, context) == PB_INVALID_CONTEXT);
    assert(pb_invoke(engine, context, 2, &in, 1, NULL, never_emit, NULL) == PB_INVALID_CONTEXT);
    pb_engine_destroy(engine);
    return 0;
}
