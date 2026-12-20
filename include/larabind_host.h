#ifndef LARABIND_HOST_H
#define LARABIND_HOST_H

#include "larabind.h"

typedef struct pb_host pb_host;
typedef struct pb_output pb_output;

/* PHP callbacks return on the owning thread before the native call ends. */
typedef pb_status (*pb_host_callback)(
    void *, uint64_t, const pb_value *, size_t, pb_output *
);

pb_host *pb_host_open(void);
pb_status pb_host_close(pb_host *host);
pb_status pb_host_load(pb_host *host, const char *path);
/* Validate the generated provider's 64-byte ASCII digest before registration. */
pb_status pb_host_load_verified(pb_host *host, const char *path, const char *digest, size_t len);
pb_status pb_host_register(
    pb_host *host, uint64_t id, const char *name, size_t name_len,
    const uint32_t *tags, size_t count, uint32_t result_tag,
    pb_host_callback callback, void *state
);
/* Owner-thread only. Borrow count bytes. UINT32_MAX ignores the result. */
pb_status pb_host_check_signature(pb_host *host, uint64_t id, const char *tags, size_t count, uint32_t result);
pb_status pb_host_enter(pb_host *host, uint64_t *context);
pb_status pb_host_leave(pb_host *host, uint64_t context);
pb_status pb_host_handle(pb_host *host, uint64_t context, uint32_t operation,
    uint32_t owner, uint32_t type, uint64_t *token);

pb_output *pb_output_new(void);
void pb_output_free(pb_output *out);
const pb_value *pb_output_value(const pb_output *out);
/* Last failing dispatch path, zero at end. Borrow the live output on its owning thread. */
uint64_t pb_output_frame(const pb_output *out, uint32_t index);
const uint8_t *pb_output_error(const pb_output *out, uint32_t field, size_t *len);
pb_status pb_output_set(pb_output *out, const pb_value *value);
pb_status pb_output_fail(
    pb_output *out, const char *language, size_t language_len,
    const char *code, size_t code_len, const char *message, size_t message_len
);
pb_status pb_host_call(
    pb_host *host, uint64_t context, uint64_t id, const pb_value *args,
    size_t count, pb_output *out
);

#endif
