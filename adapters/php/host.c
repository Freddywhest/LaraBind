#define _XOPEN_SOURCE 700
#include "larabind_host.h"
#include "larabind_module.h"

#include <dlfcn.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>

#define MAX_BUFFER (16 * 1024 * 1024)
#define MAX_MODULES 128

#define TRACE_LIMIT 32

/* Value-only stack for synchronous module calls on this thread. PHP reentry
 * starts a fresh trace and restores its parent. No argument or engine pointer
 * survives a call. The native ABI forbids unwinding across this boundary. */
typedef struct {
    uint64_t ids[TRACE_LIMIT];
    uint32_t depth, count;
    pb_status last;
} dispatch_trace;
static _Thread_local dispatch_trace trace;

static pb_status traced_invoke(pb_engine *engine, uint64_t context, uint64_t id,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error error) {
    uint32_t depth = trace.depth;
    if (depth >= TRACE_LIMIT) {
        return pb_invoke(engine, context, id, args, count, sink, emit, error);
    }
    trace.ids[depth] = id;
    trace.depth = depth + 1;
    trace.count = 0;
    pb_status status = pb_invoke(engine, context, id, args, count, sink, emit, error);
    trace.depth = depth;
    if (status == PB_OK) trace.count = 0;
    else if (!trace.count || trace.last != status) trace.count = depth + 1;
    trace.last = status;
    return status;
}

struct pb_output {
    uint64_t frames[TRACE_LIMIT];
    uint32_t frame_count;
    pb_value value;
    int has_value;
    char *errors[3];
    size_t lengths[3];
};

typedef struct callback_slot {
    pb_host_callback callback;
    void *state;
    struct callback_slot *next;
} callback_slot;

struct pb_host {
    pb_engine *engine;
    pthread_t owner;
    callback_slot *callbacks;
    size_t contexts;
};

typedef const uint8_t *(*manifest_entry)(void);

typedef struct loaded_module {
    char *path;
    pb_module_entry entry;
    manifest_entry manifest;
} loaded_module;

/* Modules may contain a running Go runtime. Keep their image mapped until
 * process exit, including when lookup or registration fails. */
static pthread_mutex_t module_lock = PTHREAD_MUTEX_INITIALIZER;
static loaded_module modules[MAX_MODULES];
static size_t module_count;
static const pb_module_api module_api = {
    PB_ABI_MAJOR, PB_ABI_MINOR, sizeof(pb_module_api), pb_register_module, traced_invoke,
    pb_handle_op, pb_handle_new_owned
};

static int owns(const pb_host *host) {
    return host != NULL && pthread_equal(host->owner, pthread_self());
}

pb_host *pb_host_open(void) {
    pb_host *host = calloc(1, sizeof(*host));
    if (host == NULL) {
        return NULL;
    }
    if (pb_engine_create(PB_ABI_MAJOR, PB_ABI_MINOR, &host->engine) != PB_OK) {
        free(host);
        return NULL;
    }
    host->owner = pthread_self();
    return host;
}

pb_status pb_host_close(pb_host *host) {
    if (!owns(host) || host->contexts != 0) {
        return PB_INVALID_CONTEXT;
    }
    pb_engine_destroy(host->engine);
    while (host->callbacks != NULL) {
        callback_slot *slot = host->callbacks;
        host->callbacks = slot->next;
        free(slot);
    }
    free(host);
    return PB_OK;
}

static pb_status load_module(pb_host *host, const char *path, const char *digest) {
    if (!owns(host) || host->contexts != 0 || path == NULL || path[0] != '/') {
        return PB_INVALID_ARGUMENT;
    }
    char *resolved = realpath(path, NULL);
    if (resolved == NULL) {
        return PB_INVALID_ARGUMENT;
    }

    pthread_mutex_lock(&module_lock);
    loaded_module module = {0};
    size_t index;
    for (index = 0; index < module_count; ++index) {
        if (strcmp(modules[index].path, resolved) == 0) {
            module = modules[index];
            break;
        }
    }
    if (index == module_count && module_count < MAX_MODULES) {
        void *image = dlopen(resolved, RTLD_NOW | RTLD_LOCAL);
        if (image != NULL) {
            module = (loaded_module){
                resolved, (pb_module_entry)dlsym(image, "polybind_register_v1"),
                (manifest_entry)dlsym(image, "polybind_manifest_v1"),
            };
            modules[module_count++] = module;
            resolved = NULL;
        }
    }
    pthread_mutex_unlock(&module_lock);

    free(resolved);
    if (module.entry == NULL) {
        return PB_UNSUPPORTED;
    }
    if (digest != NULL) {
        const uint8_t *actual = module.manifest != NULL ? module.manifest() : NULL;
        if (actual == NULL || memcmp(actual, digest, 64) != 0) {
            return PB_INCOMPATIBLE_ABI;
        }
    }
    return module.entry(host->engine, &module_api);
}

pb_status pb_host_load(pb_host *host, const char *path) {
    return load_module(host, path, NULL);
}

pb_status pb_host_load_verified(pb_host *host, const char *path, const char *digest, size_t len) {
    if (digest == NULL || len != 64) {
        return PB_INVALID_ARGUMENT;
    }
    for (size_t i = 0; i < len; ++i) {
        const char c = digest[i];
        if ((c < '0' || c > '9') && (c < 'a' || c > 'f')) {
            return PB_INVALID_ARGUMENT;
        }
    }
    return load_module(host, path, digest);
}

pb_status pb_host_check_signature(pb_host *host, uint64_t id, const char *tags, size_t count, uint32_t result) {
    if (!owns(host)) return PB_INVALID_CONTEXT;
    return pb_check_signature(host->engine, id, (const uint8_t *)tags, count, result);
}

pb_status pb_host_enter(pb_host *host, uint64_t *context) {
    if (!owns(host)) {
        return PB_INVALID_CONTEXT;
    }
    pb_status status = pb_context_enter(host->engine, context);
    if (status == PB_OK) {
        ++host->contexts;
    }
    return status;
}

pb_status pb_host_leave(pb_host *host, uint64_t context) {
    if (!owns(host)) {
        return PB_INVALID_CONTEXT;
    }
    pb_status status = pb_context_leave(host->engine, context);
    if (status == PB_OK) {
        --host->contexts;
    }
    return status;
}

pb_status pb_host_handle(pb_host *host, uint64_t context, uint32_t operation,
    uint32_t owner, uint32_t type, uint64_t *token) {
    if (!owns(host)) {
        return PB_INVALID_CONTEXT;
    }
    return pb_handle_op(host->engine, context, operation, owner, type, token);
}

pb_output *pb_output_new(void) {
    return calloc(1, sizeof(pb_output));
}

static void clear_output(pb_output *out) {
    if (out->has_value && (out->value.tag == PB_TEXT || out->value.tag == PB_BYTES)) {
        free((void *)out->value.payload.span.data);
    }
    for (size_t i = 0; i < 3; ++i) {
        free(out->errors[i]);
    }
    memset(out, 0, sizeof(*out));
}

void pb_output_free(pb_output *out) {
    if (out != NULL) {
        clear_output(out);
        free(out);
    }
}

const pb_value *pb_output_value(const pb_output *out) {
    return out->has_value ? &out->value : NULL;
}

const uint8_t *pb_output_error(const pb_output *out, uint32_t field, size_t *len) {
    if (field > 2 || len == NULL) {
        return NULL;
    }
    *len = out->lengths[field];
    return (const uint8_t *)out->errors[field];
}

pb_status pb_output_set(pb_output *out, const pb_value *value) {
    if (out->has_value || out->errors[0] != NULL || value == NULL || value->tag > PB_HANDLE) {
        return PB_INVALID_ARGUMENT;
    }
    pb_value copy = *value;
    if (value->tag == PB_TEXT || value->tag == PB_BYTES) {
        pb_span span = value->payload.span;
        if (span.len > MAX_BUFFER || (span.len != 0 && span.data == NULL)) {
            return PB_INVALID_ARGUMENT;
        }
        copy.payload.span.data = NULL;
        if (span.len != 0) {
            uint8_t *bytes = malloc(span.len);
            if (bytes == NULL) {
                return PB_INTERNAL_ERROR;
            }
            memcpy(bytes, span.data, span.len);
            copy.payload.span.data = bytes;
        }
    }
    out->value = copy;
    out->has_value = 1;
    return PB_OK;
}

pb_status pb_output_fail(pb_output *out, const char *language, size_t language_len,
    const char *code, size_t code_len, const char *message, size_t message_len) {
    const char *fields[] = {language, code, message};
    const size_t lengths[] = {language_len, code_len, message_len};
    if (out->has_value || out->errors[0] != NULL) {
        return PB_INVALID_ARGUMENT;
    }
    for (size_t i = 0; i < 3; ++i) {
        if (lengths[i] > MAX_BUFFER || (lengths[i] != 0 && fields[i] == NULL)) {
            clear_output(out);
            return PB_INVALID_ARGUMENT;
        }
        out->errors[i] = malloc(lengths[i] + 1);
        if (out->errors[i] == NULL) {
            clear_output(out);
            return PB_INTERNAL_ERROR;
        }
        if (lengths[i] != 0) {
            memcpy(out->errors[i], fields[i], lengths[i]);
        }
        out->errors[i][lengths[i]] = '\0';
        out->lengths[i] = lengths[i];
    }
    return PB_OK;
}

static pb_status copy_value(void *sink, const pb_value *value) {
    return pb_output_set(sink, value);
}

static pb_status copy_error(void *sink, pb_span language, pb_span code, pb_span message) {
    return pb_output_fail(sink, (const char *)language.data, language.len,
        (const char *)code.data, code.len, (const char *)message.data, message.len);
}

pb_status pb_host_call(pb_host *host, uint64_t context, uint64_t id,
    const pb_value *args, size_t count, pb_output *out) {
    if (!owns(host) || out == NULL) {
        return PB_INVALID_ARGUMENT;
    }
    clear_output(out);
    dispatch_trace saved = trace;
    trace.depth = 0;
    pb_status status = traced_invoke(host->engine, context, id, args, count, out, copy_value, copy_error);
    if (status != PB_OK) {
        out->frame_count = trace.count;
        memcpy(out->frames, trace.ids, trace.count * sizeof(uint64_t));
    }
    trace = saved;
    return status;
}

/* Borrow a live output until its next reset. Export ID zero is reserved. */
uint64_t pb_output_frame(const pb_output *out, uint32_t index) {
    return out && index < out->frame_count ? out->frames[index] : 0;
}

static pb_status call_php(void *state, pb_engine *engine, uint64_t context,
    const pb_value *args, size_t count, void *sink, pb_emit_value value, pb_emit_error error) {
    callback_slot *slot = state;
    pb_output out = {0};
    (void)engine;
    pb_status status = slot->callback(slot->state, context, args, count, &out);
    if (status == PB_OK && out.has_value && out.errors[0] == NULL) {
        status = value(sink, &out.value);
    } else if (status == PB_OK || out.has_value) {
        status = PB_INVALID_ARGUMENT;
    } else if (out.errors[0] != NULL) {
        pb_status emitted = error(sink, (pb_span){(const uint8_t *)out.errors[0], out.lengths[0]},
            (pb_span){(const uint8_t *)out.errors[1], out.lengths[1]},
            (pb_span){(const uint8_t *)out.errors[2], out.lengths[2]});
        if (emitted != PB_OK) {
            status = emitted;
        }
    }
    clear_output(&out);
    return status;
}

pb_status pb_host_register(pb_host *host, uint64_t id, const char *name, size_t name_len,
    const uint32_t *tags, size_t count, uint32_t result_tag, pb_host_callback callback, void *state) {
    if (!owns(host) || callback == NULL || host->contexts != 0) {
        return PB_INVALID_ARGUMENT;
    }
    callback_slot *slot = malloc(sizeof(*slot));
    if (slot == NULL) {
        return PB_INTERNAL_ERROR;
    }
    *slot = (callback_slot){callback, state, host->callbacks};
    pb_export export = {id, {(const uint8_t *)name, name_len}, tags, count, result_tag, 0, call_php};
    pb_module module = {PB_ABI_MAJOR, PB_ABI_MINOR, sizeof(module), 0, slot, &export, 1};
    pb_status status = pb_register_module(host->engine, &module);
    if (status != PB_OK) {
        free(slot);
    } else {
        host->callbacks = slot;
    }
    return status;
}
