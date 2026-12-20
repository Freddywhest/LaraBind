#ifndef LARABIND_GENERATED_GO_BRIDGE_H
#define LARABIND_GENERATED_GO_BRIDGE_H

#include "larabind_go.h"
#include <stdlib.h>
#include <string.h>

static inline pb_status report_go_error(void *sink, pb_emit_error emit) {
    static const char message[] = "Go export returned an error";
    pb_status status = emit(sink, (pb_span){(const uint8_t *)"go", 2},
        (pb_span){(const uint8_t *)"GO_ERROR", 8},
        (pb_span){(const uint8_t *)message, sizeof(message) - 1});
    return status == PB_OK ? PB_EXECUTION_FAILED : status;
}

static inline pb_status report_go_failure(void *sink, pb_emit_error emit, pb_status status,
    const char *lang, size_t lang_len, const char *code, size_t code_len,
    const char *msg, size_t msg_len) {
    pb_status rc = emit(sink, (pb_span){(const uint8_t *)lang, lang_len},
        (pb_span){(const uint8_t *)code, code_len},
        (pb_span){(const uint8_t *)msg, msg_len});
    return rc == PB_OK ? status : rc;
}

static inline pb_value make_scalar(uint32_t tag, int64_t integer, double floating,
    const void *data, size_t len) {
    pb_value value = {.tag = tag};
    switch (tag) {
        case PB_I64: value.payload.integer = integer; break;
        case PB_BOOL: value.payload.boolean = integer != 0; break;
        case PB_F64: value.payload.floating = floating; break;
        case PB_TEXT:
        case PB_BYTES: value.payload.span = (pb_span){data, len}; break;
        case PB_HANDLE: value.payload.handle = (uint64_t)integer; break;
    }
    return value;
}

static inline pb_span scalar_span(const pb_value *value) {
    return value->payload.span;
}

static inline double scalar_float(const pb_value *value) {
    return value->payload.floating;
}

static inline int scalar_bool(const pb_value *value) {
    return value->payload.boolean != 0;
}

typedef struct binding_result {
    pb_value value;
    pb_span failure[3];
    int has_value;
} binding_result;

static inline void free_binding_result(binding_result *result) {
    if (result->has_value && (result->value.tag == PB_TEXT || result->value.tag == PB_BYTES)) {
        free((void *)result->value.payload.span.data);
    }
    for (size_t i = 0; i < 3; i++) {
        free((void *)result->failure[i].data);
    }
}

static inline pb_status binding_copy_span(pb_span *result, pb_span source) {
    if (source.len == 0) {
        *result = (pb_span){NULL, 0};
        return PB_OK;
    }
    uint8_t *bytes = malloc(source.len);
    if (bytes == NULL) {
        return PB_INTERNAL_ERROR;
    }
    memcpy(bytes, source.data, source.len);
    *result = (pb_span){bytes, source.len};
    return PB_OK;
}

static inline pb_status capture_binding(void *sink, const pb_value *value) {
    binding_result *result = sink;
    result->value = *value;
    if (value->tag == PB_TEXT || value->tag == PB_BYTES) {
        pb_status status = binding_copy_span(&result->value.payload.span, value->payload.span);
        if (status != PB_OK) {
            return status;
        }
    }
    result->has_value = 1;
    return PB_OK;
}

static inline pb_status capture_binding_error(void *sink, pb_span language, pb_span code, pb_span message) {
    binding_result *result = sink;
    const pb_span fields[] = {language, code, message};
    for (size_t i = 0; i < 3; i++) {
        pb_status status = binding_copy_span(&result->failure[i], fields[i]);
        if (status != PB_OK) {
            return status;
        }
    }
    return PB_OK;
}

static inline pb_status invoke_binding(void *state, pb_engine *engine, uint64_t scope,
    uint64_t id, pb_value *args, size_t count, binding_result *result) {
    return pb_go_forward(state, engine, scope, id, args, count, result, capture_binding, capture_binding_error);
}

#endif
