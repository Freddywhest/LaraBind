#include "_cgo_export.h"
#include "larabind_go.h"

#define ENTRY(name, op) \
static pb_status name(void *state, pb_engine *engine, uint64_t context, \
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error failure) { \
    return pb_go_dispatch(op, state, engine, context, (pb_value *)args, count, sink, emit, failure); \
}
ENTRY(leaf, 0)
ENTRY(to_rust, 1)
ENTRY(to_php, 2)
ENTRY(nested, 3)
ENTRY(binary, 4)
ENTRY(panic_probe, 5)
ENTRY(object_chain, 6)
ENTRY(split_leaf, 7)
ENTRY(split_to_rust, 8)
ENTRY(tx_write, 9)
ENTRY(store_new, 10)
ENTRY(store_mutate, 11)
ENTRY(store_retain, 12)
ENTRY(store_release, 13)
ENTRY(store_count, 14)
ENTRY(store_drops, 15)
ENTRY(store_wrong_type, 16)
ENTRY(store_forward_rust, 17)
ENTRY(store_fail_after_new, 18)

ENTRY(reader_open, 19)
ENTRY(reader_pull, 20)
ENTRY(reader_close, 21)
ENTRY(reader_count, 22)
ENTRY(reader_rust, 23)
ENTRY(reader_php, 24)

static void reader_drop(void *store, uint64_t token) {
    (void)store;
    pb_fixture_reader_drop(token);
}

pb_status pb_reader_new(void *state, pb_engine *engine, uint64_t context, uint64_t *token) {
    return pb_go_handle_new_owned(state, engine, context, 3, 3, reader_drop, token);
}

static void owner_drop(void *store, uint64_t token) {
    (void)store;
    pb_fixture_go_drop(token);
}

pb_status pb_fixture_go_new(void *state, pb_engine *engine, uint64_t context, uint64_t *token) {
    return pb_go_handle_new_owned(state, engine, context, 3, 1, owner_drop, token);
}

#define EXPORT(id, name, args, count, result, entry) \
    {id, {(const uint8_t *)name, sizeof(name)-1}, args, count, result, 0, entry}

pb_status polybind_register_v1(pb_engine *engine, const pb_module_api *api) {
    static const uint32_t pid[] = {PB_I64, PB_I64};
#ifndef PB_SPLIT_PROBE
    static const uint32_t bytes[] = {PB_BYTES};
    static const uint32_t handle[] = {PB_HANDLE};
    static const uint32_t tx_args[] = {PB_HANDLE, PB_TEXT};
    static const uint32_t integer[] = {PB_I64};
#endif
    static const pb_export exports[] = {
#ifndef PB_SPLIT_PROBE
        EXPORT(210, "go.reader.open", integer, 1, PB_HANDLE, reader_open),
        EXPORT(211, "go.reader.pull", handle, 1, PB_BYTES, reader_pull),
        EXPORT(212, "go.reader.close", handle, 1, PB_I64, reader_close),
        EXPORT(213, "go.reader.count", NULL, 0, PB_I64, reader_count),
        EXPORT(214, "go.reader.rust", handle, 1, PB_BYTES, reader_rust),
        EXPORT(215, "go.reader.php", handle, 1, PB_BYTES, reader_php),
        EXPORT(20, "go.leaf", pid, 2, PB_I64, leaf),
        EXPORT(21, "go.to_rust", pid, 2, PB_I64, to_rust),
        EXPORT(22, "go.to_php", pid, 2, PB_I64, to_php),
        EXPORT(23, "go.nested_error", pid, 2, PB_I64, nested),
        EXPORT(24, "go.binary", bytes, 1, PB_BYTES, binary),
        EXPORT(26, "go.object_chain", handle, 1, PB_HANDLE, object_chain),
        EXPORT(27, "go.tx_write", tx_args, 2, PB_BOOL, tx_write),
        EXPORT(25, "go.panic", NULL, 0, PB_I64, panic_probe),
        EXPORT(110, "go.store.new", integer, 1, PB_HANDLE, store_new),
        EXPORT(111, "go.store.mutate", handle, 1, PB_I64, store_mutate),
        EXPORT(112, "go.store.retain", handle, 1, PB_I64, store_retain),
        EXPORT(113, "go.store.release", handle, 1, PB_I64, store_release),
        EXPORT(114, "go.store.count", NULL, 0, PB_I64, store_count),
        EXPORT(115, "go.store.drops", NULL, 0, PB_I64, store_drops),
        EXPORT(116, "go.store.wrong_type", handle, 1, PB_I64, store_wrong_type),
        EXPORT(117, "go.store.forward_rust", handle, 1, PB_I64, store_forward_rust),
        EXPORT(118, "go.store.fail_after_new", NULL, 0, PB_I64, store_fail_after_new),
#endif
#if defined(PB_SPLIT_PROBE) || defined(PB_AGGREGATED_PROBE)
        EXPORT(40, "go.split_leaf", pid, 2, PB_I64, split_leaf),
        EXPORT(41, "go.split_to_rust", pid, 2, PB_I64, split_to_rust),
#endif
    };
    return pb_go_register(engine, api, exports, sizeof(exports) / sizeof(*exports));
}
