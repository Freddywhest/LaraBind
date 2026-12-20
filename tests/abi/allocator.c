#include "larabind_host.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Only the bridge translation unit uses these test allocator symbols.
 * Model recoverable C allocation failure, not a process-wide Rust OOM. */
static void *active[32];
static size_t live;
static size_t fail_at;
static size_t allocations, allocated_bytes, copies, copied_bytes;

void *pb_test_copy(void *destination, const void *source, size_t bytes) {
    ++copies;
    copied_bytes += bytes;
    return memcpy(destination, source, bytes);
}

static int reject_allocation(void) {
    return fail_at != 0 && --fail_at == 0;
}

static void *record(void *allocation, size_t bytes) {
    ++allocations;
    allocated_bytes += bytes;
    assert(allocation != NULL);
    for (size_t i = 0; i < sizeof(active) / sizeof(active[0]); ++i) {
        if (active[i] == NULL) {
            active[i] = allocation;
            ++live;
            return allocation;
        }
    }
    abort();
}

void *pb_test_malloc(size_t bytes) {
    return reject_allocation() ? NULL : record(malloc(bytes), bytes);
}

void *pb_test_calloc(size_t count, size_t size) {
    return reject_allocation() ? NULL : record(calloc(count, size), count * size);
}

void pb_test_free(void *allocation) {
    if (allocation == NULL) {
        return;
    }
    for (size_t i = 0; i < sizeof(active) / sizeof(active[0]); ++i) {
        if (active[i] == allocation) {
            active[i] = NULL;
            --live;
            free(allocation);
            return;
        }
    }
    abort();
}

static size_t payload_size = 3;

static pb_status return_bytes(void *state, uint64_t context,
    const pb_value *args, size_t count, pb_output *out) {
    (void)state;
    (void)context;
    (void)args;
    assert(count == 0);
    static const uint8_t bytes[65536] = {0, 0x7f, 0xff};
    pb_value value = {.tag = PB_BYTES, .payload.span = {bytes, payload_size}};
    return pb_output_set(out, &value);
}

static pb_status return_error(void *state, uint64_t context,
    const pb_value *args, size_t count, pb_output *out) {
    (void)state;
    (void)context;
    (void)args;
    assert(count == 0);
    pb_status status = pb_output_fail(out, "php", 3, "PROBE", 5, "fixture", 7);
    return status == PB_OK ? PB_EXECUTION_FAILED : status;
}

static void empty_result(const pb_output *out) {
    assert(pb_output_value(out) == NULL);
    for (unsigned int i = 0; i < 3; ++i) {
        size_t length = 99;
        assert(pb_output_error(out, i, &length) == NULL);
        assert(length == 0);
    }
}

int main(void) {
    fail_at = 1;
    assert(pb_host_open() == NULL && live == 0);
    pb_host *host = pb_host_open();
    assert(host != NULL && live == 1);

    fail_at = 1;
    assert(pb_host_register(host, 1, "fixture.bytes", 13, NULL, 0, PB_BYTES, return_bytes, NULL)
        == PB_INTERNAL_ERROR);
    assert(live == 1);
    assert(pb_host_register(host, 1, "fixture.bytes", 13, NULL, 0, PB_BYTES, return_bytes, NULL) == PB_OK);
    assert(pb_host_register(host, 2, "fixture.error", 13, NULL, 0, PB_NULL, return_error, NULL) == PB_OK);
    assert(live == 3);

    uint64_t context = 0;
    assert(pb_host_enter(host, &context) == PB_OK);
    fail_at = 1;
    assert(pb_output_new() == NULL && live == 3);
    pb_output *out = pb_output_new();
    assert(out != NULL && live == 4);

    const size_t sizes[] = {0, 3, 65536};
    for (size_t i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        payload_size = sizes[i];
        allocations = allocated_bytes = copies = copied_bytes = 0;
        for (size_t call = 0; call < 1024; ++call) {
            assert(pb_host_call(host, context, 1, NULL, 0, out) == PB_OK);
            const pb_value *result = pb_output_value(out);
            assert(result && result->tag == PB_BYTES && result->payload.span.len == payload_size);
            assert(live == (payload_size ? 5 : 4));
        }
        assert(allocations == (payload_size ? 2048 : 0) && copies == allocations);
        assert(allocated_bytes == 2048 * payload_size && copied_bytes == allocated_bytes);
        printf("C callback payload=%zu calls=1024 allocations=%zu allocated_bytes=%zu copies=%zu copied_bytes=%zu\n",
            payload_size, allocations, allocated_bytes, copies, copied_bytes);
    }
    payload_size = 3;

    /* Fail in the callback copy, then in the caller's result copy. */
    for (size_t stage = 1; stage <= 2; ++stage) {
        fail_at = stage;
        assert(pb_host_call(host, context, 1, NULL, 0, out) == PB_INTERNAL_ERROR);
        assert(fail_at == 0 && live == 4);
        empty_result(out);
    }

    /* A structured error uses three allocations in each of the two copies. */
    for (size_t stage = 1; stage <= 6; ++stage) {
        fail_at = stage;
        assert(pb_host_call(host, context, 2, NULL, 0, out) == PB_INTERNAL_ERROR);
        assert(fail_at == 0 && live == 4);
        empty_result(out);
    }

    assert(pb_host_call(host, context, 1, NULL, 0, out) == PB_OK);
    const pb_value *value = pb_output_value(out);
    assert(value != NULL && value->tag == PB_BYTES);
    assert(value->payload.span.len == 3 && memcmp(value->payload.span.data, "\0\x7f\xff", 3) == 0);
    assert(live == 5);
    assert(pb_host_call(host, context, 2, NULL, 0, out) == PB_EXECUTION_FAILED);
    assert(live == 7);
    size_t length;
    const uint8_t *code = pb_output_error(out, 1, &length);
    assert(length == 5 && memcmp(code, "PROBE", length) == 0);
    pb_output_free(out);
    assert(live == 3);
    assert(pb_host_leave(host, context) == PB_OK);
    assert(pb_host_close(host) == PB_OK && live == 0);
    return 0;
}
