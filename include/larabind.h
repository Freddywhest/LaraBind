#ifndef LARABIND_H
#define LARABIND_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PB_ABI_MAJOR UINT32_C(1)
#define PB_ABI_MINOR UINT32_C(2)

typedef uint32_t pb_status;
#define PB_OK UINT32_C(0)
#define PB_INVALID_ARGUMENT UINT32_C(1)
#define PB_INCOMPATIBLE_ABI UINT32_C(2)
#define PB_UNSUPPORTED UINT32_C(3)
#define PB_INVALID_CONTEXT UINT32_C(4)
#define PB_UNKNOWN_EXPORT UINT32_C(5)
#define PB_DUPLICATE_EXPORT UINT32_C(6)
#define PB_EXECUTION_FAILED UINT32_C(7)
#define PB_INTERNAL_ERROR UINT32_C(8)
#define PB_INVALID_HANDLE UINT32_C(9)

typedef uint32_t pb_value_tag;
#define PB_NULL UINT32_C(0)
#define PB_BOOL UINT32_C(1)
#define PB_I64 UINT32_C(2)
#define PB_F64 UINT32_C(3)
#define PB_TEXT UINT32_C(4)
#define PB_BYTES UINT32_C(5)
#define PB_HANDLE UINT32_C(6)

typedef struct pb_span {
    const uint8_t *data;
    size_t len;
} pb_span;

/* Borrowed for the synchronous call. The selected tag determines the
 * active union member. Boolean values are encoded as 0 or 1. */
typedef struct pb_value {
    pb_value_tag tag;
    uint32_t reserved;
    union {
        uint64_t boolean;
        uint64_t handle;
        int64_t integer;
        double floating;
        pb_span span;
    } payload;
} pb_value;

typedef struct pb_engine pb_engine;
typedef uint64_t pb_context_id;
typedef uint64_t pb_export_id;

/* A successful emit copies value data before it returns. An invocation
 * must emit once on success and must never retain this callback or sink. */
typedef pb_status (*pb_emit_value)(void *sink, const pb_value *value);

/* Copies all spans. Empty source details may be omitted. A failed call
 * may return a status without an error record if reporting itself fails. */
typedef pb_status (*pb_emit_error)(
    void *sink, pb_span language, pb_span code, pb_span message
);

typedef pb_status (*pb_invoke_export)(
    void *module_state,
    pb_engine *engine,
    pb_context_id context,
    const pb_value *args,
    size_t arg_count,
    void *sink,
    pb_emit_value emit_value,
    pb_emit_error emit_error
);

typedef struct pb_export {
    pb_export_id id;
    pb_span name;
    const pb_value_tag *arg_tags;
    size_t arg_count;
    pb_value_tag result_tag;
    uint32_t reserved;
    pb_invoke_export invoke;
} pb_export;

typedef struct pb_module {
    uint32_t abi_major;
    uint32_t abi_minor;
    uint32_t struct_size;
    uint32_t reserved;
    void *state;
    const pb_export *exports;
    size_t export_count;
} pb_module;

/* Candidate bootstrap API. No definition is provided by this header.
 * The core owns engine storage. Outputs are initialized before dispatch.
 * Registration copies descriptors and retains callback/state identity.
 * Keep module state and code alive until after engine destruction.
 * Calls belong to the engine creator thread. Close every context before
 * destroying the engine and never race destruction against another call.
 * A callback may re-enter pb_invoke synchronously and must not unwind. */
pb_status pb_engine_create(uint32_t abi_major, uint32_t abi_minor, pb_engine **out);
void pb_engine_destroy(pb_engine *engine);
/* Borrow one byte per argument for this call. UINT32_MAX ignores the result. */
pb_status pb_check_signature(pb_engine *engine, uint64_t id, const uint8_t *tags, size_t count, uint32_t result);
pb_status pb_register_module(pb_engine *engine, const pb_module *module);
pb_status pb_context_enter(pb_engine *engine, pb_context_id *out);
pb_status pb_context_leave(pb_engine *engine, pb_context_id context);

/* Owner and type IDs are application-assigned and nonzero. A token is
 * scoped to its originating context. Copies of a token borrow the reference.
 * Owner runtimes keep their own object storage and clear it on scope exit.
 * NEW sets the first owned token. RELEASE sets *token to zero on final release. */
#define PB_HANDLE_NEW UINT32_C(0)
#define PB_HANDLE_CHECK UINT32_C(1)
#define PB_HANDLE_RETAIN UINT32_C(2)
#define PB_HANDLE_RELEASE UINT32_C(3)
pb_status pb_handle_op(pb_engine *engine, pb_context_id context, uint32_t operation,
    uint32_t owner, uint32_t type, uint64_t *token);
/* Native owner callback uses only a module-lifetime store identity and the
 * invalidated token. It must not unwind or call back into this engine. */
typedef void (*pb_handle_drop)(void *store, uint64_t token);
pb_status pb_handle_new_owned(pb_engine *engine, pb_context_id context,
    uint32_t owner, uint32_t type, pb_handle_drop drop, void *store, uint64_t *token);

pb_status pb_invoke(
    pb_engine *engine,
    pb_context_id context,
    pb_export_id id,
    const pb_value *args,
    size_t arg_count,
    void *sink,
    pb_emit_value emit_value,
    pb_emit_error emit_error
);

#ifdef __cplusplus
}
#endif

#endif
