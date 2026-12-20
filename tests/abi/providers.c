/* Exercise cross-built native providers without requiring a target PHP binary. */
#include "larabind_host.h"

#include <assert.h>
#include <unistd.h>

static pb_status leaf(void *state, uint64_t context, const pb_value *args,
                      size_t count, pb_output *out) {
    assert(context != 0 && count == 2);
    assert(args[0].tag == PB_I64 && args[0].payload.integer == 7);
    assert(args[1].tag == PB_I64 && args[1].payload.integer == getpid());
    ++*(int *)state;
    pb_value result = {.tag = PB_I64, .payload.integer = 17};
    return pb_output_set(out, &result);
}

int main(int argc, char **argv) {
    assert(argc == 3);
    int callbacks = 0;
    pb_host *host = pb_host_open();
    assert(host);
    assert(pb_host_load(host, argv[1]) == PB_OK);
    assert(pb_host_load(host, argv[2]) == PB_OK);
    const uint32_t tags[] = {PB_I64, PB_I64};
    assert(pb_host_register(host, 1, "php.leaf", 8, tags, 2, PB_I64, leaf, &callbacks) == PB_OK);
    uint64_t scope = 0;
    assert(pb_host_enter(host, &scope) == PB_OK);
    const pb_value inputs[] = {
        {.tag = PB_I64, .payload.integer = 7},
        {.tag = PB_I64, .payload.integer = getpid()}
    };
    const int ids[] = {10, 20, 11, 21, 12, 22};
    const int expected[] = {107, 1007, 1007, 107, 17, 17};
    for (size_t i = 0; i < sizeof(ids)/sizeof(ids[0]); ++i) {
        pb_output *out = pb_output_new();
        assert(out);
        assert(pb_host_call(host, scope, ids[i], inputs, 2, out) == PB_OK);
        const pb_value *value = pb_output_value(out);
        assert(value && value->tag == PB_I64 && value->payload.integer == expected[i]);
        pb_output_free(out);
    }
    assert(callbacks == 2);
    assert(pb_host_leave(host, scope) == PB_OK);
    pb_output *out = pb_output_new();
    assert(out);
    assert(pb_host_call(host, scope, 10, inputs, 2, out) == PB_INVALID_CONTEXT);
    pb_output_free(out);
    assert(pb_host_close(host) == PB_OK);
    return 0;
}
