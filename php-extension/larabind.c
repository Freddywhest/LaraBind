#include <php.h>
#include <zend_exceptions.h>

#include "larabind_host.h"

#define MAX_ARGS 256
#define MAX_BYTES (16 * 1024 * 1024)

typedef struct extension_host extension_host;

typedef struct php_export {
    extension_host *owner;
    zval callable;
    struct php_export *next;
} php_export;

struct extension_host {
    pb_host *native;
    php_export *exports;
    HashTable contexts;
    bool bailed_out;
};

static int host_resource;

static void release_host(zend_resource *resource) {
    extension_host *host = resource->ptr;
    if (host->native != NULL) {
        zend_ulong context;
        ZEND_HASH_FOREACH_NUM_KEY(&host->contexts, context) {
            (void)pb_host_leave(host->native, context);
        } ZEND_HASH_FOREACH_END();
        (void)pb_host_close(host->native);
    }
    while (host->exports != NULL) {
        php_export *slot = host->exports;
        host->exports = slot->next;
        zval_ptr_dtor(&slot->callable);
        efree(slot);
    }
    zend_hash_destroy(&host->contexts);
    efree(host);
}

static extension_host *fetch_host(zval *resource) {
    return zend_fetch_resource(Z_RES_P(resource), "LaraBind host", host_resource);
}

static bool encode(zval *pair, pb_value *out) {
    if (pair == NULL || Z_TYPE_P(pair) != IS_ARRAY || zend_hash_num_elements(Z_ARRVAL_P(pair)) != 2) {
        return false;
    }
    zval *tag = zend_hash_index_find(Z_ARRVAL_P(pair), 0);
    zval *data = zend_hash_index_find(Z_ARRVAL_P(pair), 1);
    if (tag == NULL || data == NULL || Z_TYPE_P(tag) != IS_LONG || Z_LVAL_P(tag) < 0 || Z_LVAL_P(tag) > PB_HANDLE) {
        return false;
    }
    *out = (pb_value){.tag = (uint32_t)Z_LVAL_P(tag)};
    switch (out->tag) {
        case PB_NULL:
            return Z_TYPE_P(data) == IS_NULL;
        case PB_BOOL:
            out->payload.boolean = Z_TYPE_P(data) == IS_TRUE;
            return Z_TYPE_P(data) == IS_TRUE || Z_TYPE_P(data) == IS_FALSE;
        case PB_I64:
            if (Z_TYPE_P(data) != IS_LONG) return false;
            out->payload.integer = Z_LVAL_P(data);
            return true;
        case PB_HANDLE:
            if (Z_TYPE_P(data) != IS_LONG || Z_LVAL_P(data) <= 0) return false;
            out->payload.handle = (uint64_t)Z_LVAL_P(data);
            return true;
        case PB_F64:
            if (Z_TYPE_P(data) != IS_DOUBLE) return false;
            out->payload.floating = Z_DVAL_P(data);
            return true;
        case PB_TEXT:
        case PB_BYTES:
            if (Z_TYPE_P(data) != IS_STRING || Z_STRLEN_P(data) > MAX_BYTES) return false;
            out->payload.span = (pb_span){(const uint8_t *)Z_STRVAL_P(data), Z_STRLEN_P(data)};
            return true;
        default:
            return false;
    }
}

static void decode(const pb_value *value, zval *out) {
    array_init_size(out, 2);
    add_next_index_long(out, value->tag);
    switch (value->tag) {
        case PB_BOOL: add_next_index_bool(out, value->payload.boolean != 0); break;
        case PB_I64: add_next_index_long(out, value->payload.integer); break;
        case PB_HANDLE: add_next_index_long(out, (zend_long)value->payload.handle); break;
        case PB_F64: add_next_index_double(out, value->payload.floating); break;
        case PB_TEXT:
        case PB_BYTES:
            add_next_index_stringl(out, value->payload.span.len ? (const char *)value->payload.span.data : "",
                value->payload.span.len);
            break;
        default: add_next_index_null(out); break;
    }
}

static pb_status consume_callback(zval *response, pb_output *out) {
    if (Z_TYPE_P(response) != IS_ARRAY) return PB_INVALID_ARGUMENT;
    zval *status = zend_hash_index_find(Z_ARRVAL_P(response), 0);
    zval *payload = zend_hash_index_find(Z_ARRVAL_P(response), 1);
    if (status == NULL || Z_TYPE_P(status) != IS_LONG || Z_LVAL_P(status) < 0 || Z_LVAL_P(status) > PB_INVALID_HANDLE) {
        return PB_INVALID_ARGUMENT;
    }
    if (Z_LVAL_P(status) == PB_OK) {
        pb_value value;
        return encode(payload, &value) ? pb_output_set(out, &value) : PB_INVALID_ARGUMENT;
    }
    if (payload == NULL || Z_TYPE_P(payload) != IS_ARRAY) return PB_INVALID_ARGUMENT;
    zval *fields[3];
    for (size_t i = 0; i < 3; ++i) {
        fields[i] = zend_hash_index_find(Z_ARRVAL_P(payload), i);
        if (fields[i] == NULL || Z_TYPE_P(fields[i]) != IS_STRING) return PB_INVALID_ARGUMENT;
    }
    pb_status copied = pb_output_fail(out, Z_STRVAL_P(fields[0]), Z_STRLEN_P(fields[0]),
        Z_STRVAL_P(fields[1]), Z_STRLEN_P(fields[1]), Z_STRVAL_P(fields[2]), Z_STRLEN_P(fields[2]));
    return copied == PB_OK ? (pb_status)Z_LVAL_P(status) : copied;
}

static pb_status invoke_php_export(void *state, uint64_t context, const pb_value *args, size_t count, pb_output *out) {
    php_export *slot = state;
    if (slot->owner->bailed_out || EG(exception)) return PB_EXECUTION_FAILED;
    volatile pb_status status = PB_EXECUTION_FAILED;
    /* A Zend bailout is a longjmp. It may not jump over any Rust or Go frame.
     * Request allocations made during a bailout belong to Zend teardown. */
    zend_try {
        zval parameters[2], result;
        ZVAL_LONG(&parameters[0], (zend_long)context);
        array_init_size(&parameters[1], (uint32_t)count);
        for (size_t i = 0; i < count; ++i) {
            zval argument;
            decode(&args[i], &argument);
            add_next_index_zval(&parameters[1], &argument);
        }
        ZVAL_UNDEF(&result);
        if (call_user_function(NULL, NULL, &slot->callable, &result, 2, parameters) == SUCCESS && !EG(exception)) {
            status = consume_callback(&result, out);
        }
        if (EG(exception)) {
            if (!zend_is_unwind_exit(EG(exception)) && !zend_is_graceful_exit(EG(exception))) {
                zend_clear_exception();
                (void)pb_output_fail(out, "php", 3, "CALLBACK_EXCEPTION", 18, "PHP export threw an exception", 29);
            }
            status = PB_EXECUTION_FAILED;
        }
        zval_ptr_dtor(&result);
        zval_ptr_dtor(&parameters[1]);
    } zend_catch {
        slot->owner->bailed_out = true;
        status = PB_EXECUTION_FAILED;
    } zend_end_try();
    return status;
}

PHP_FUNCTION(larabind_host_open) {
    ZEND_PARSE_PARAMETERS_NONE();
    pb_host *native = pb_host_open();
    if (native == NULL) {
        zend_throw_error(NULL, "Cannot open LaraBind host");
        RETURN_THROWS();
    }
    extension_host *host = ecalloc(1, sizeof(*host));
    host->native = native;
    zend_hash_init(&host->contexts, 4, NULL, NULL, 0);
    RETURN_RES(zend_register_resource(host, host_resource));
}

PHP_FUNCTION(larabind_host_close) {
    zval *resource;
    ZEND_PARSE_PARAMETERS_START(1, 1)
        Z_PARAM_RESOURCE(resource)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    if (host == NULL) RETURN_LONG(PB_INVALID_CONTEXT);
    pb_status status = pb_host_close(host->native);
    if (status == PB_OK) {
        host->native = NULL;
        zend_list_close(Z_RES_P(resource));
    }
    RETURN_LONG(status);
}

PHP_FUNCTION(larabind_host_check_signature) {
    zval *resource;
    zend_string *tags;
    zend_long id, result;
    ZEND_PARSE_PARAMETERS_START(4, 4)
        Z_PARAM_RESOURCE(resource)
        Z_PARAM_LONG(id)
        Z_PARAM_STR(tags)
        Z_PARAM_LONG(result)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    if (!host) RETURN_LONG(PB_INVALID_CONTEXT);
    if (id <= 0 || result < 0 || (uint64_t)result > UINT32_MAX) RETURN_LONG(PB_INVALID_ARGUMENT);
    RETURN_LONG(pb_host_check_signature(host->native, (uint64_t)id, ZSTR_VAL(tags), ZSTR_LEN(tags), (uint32_t)result));
}

PHP_FUNCTION(larabind_host_load) {
    zval *resource;
    zend_string *path, *digest = NULL;
    ZEND_PARSE_PARAMETERS_START(2, 3)
        Z_PARAM_RESOURCE(resource)
        Z_PARAM_PATH_STR(path)
        Z_PARAM_OPTIONAL
        Z_PARAM_STR(digest)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    if (host == NULL) RETURN_LONG(PB_INVALID_CONTEXT);
    RETURN_LONG(digest != NULL
        ? pb_host_load_verified(host->native, ZSTR_VAL(path), ZSTR_VAL(digest), ZSTR_LEN(digest))
        : pb_host_load(host->native, ZSTR_VAL(path)));
}

PHP_FUNCTION(larabind_host_register) {
    zval *resource, *signature, *callable;
    zend_string *name;
    zend_long id, result;
    ZEND_PARSE_PARAMETERS_START(6, 6)
        Z_PARAM_RESOURCE(resource)
        Z_PARAM_LONG(id)
        Z_PARAM_STR(name)
        Z_PARAM_ARRAY(signature)
        Z_PARAM_LONG(result)
        Z_PARAM_ZVAL(callable)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    if (host == NULL) RETURN_LONG(PB_INVALID_CONTEXT);
    const uint32_t count = zend_hash_num_elements(Z_ARRVAL_P(signature));
    if (id <= 0 || result < 0 || result > PB_HANDLE || count > MAX_ARGS || !zend_is_callable(callable, 0, NULL)) {
        RETURN_LONG(PB_INVALID_ARGUMENT);
    }
    uint32_t tags[MAX_ARGS];
    for (uint32_t i = 0; i < count; ++i) {
        zval *tag = zend_hash_index_find(Z_ARRVAL_P(signature), i);
        if (tag == NULL || Z_TYPE_P(tag) != IS_LONG || Z_LVAL_P(tag) < 0 || Z_LVAL_P(tag) > PB_HANDLE) {
            RETURN_LONG(PB_INVALID_ARGUMENT);
        }
        tags[i] = (uint32_t)Z_LVAL_P(tag);
    }
    php_export *slot = emalloc(sizeof(*slot));
    slot->owner = host;
    ZVAL_COPY(&slot->callable, callable);
    pb_status status = pb_host_register(host->native, (uint64_t)id, ZSTR_VAL(name), ZSTR_LEN(name),
        tags, count, (uint32_t)result, invoke_php_export, slot);
    if (status == PB_OK) {
        slot->next = host->exports;
        host->exports = slot;
    } else {
        zval_ptr_dtor(&slot->callable);
        efree(slot);
    }
    RETURN_LONG(status);
}

PHP_FUNCTION(larabind_host_enter) {
    zval *resource;
    ZEND_PARSE_PARAMETERS_START(1, 1)
        Z_PARAM_RESOURCE(resource)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    uint64_t context;
    if (host == NULL || pb_host_enter(host->native, &context) != PB_OK) {
        zend_throw_error(NULL, "Cannot enter LaraBind context");
        RETURN_THROWS();
    }
    zend_hash_index_add_empty_element(&host->contexts, context);
    RETURN_LONG((zend_long)context);
}

PHP_FUNCTION(larabind_host_leave) {
    zval *resource;
    zend_long context;
    ZEND_PARSE_PARAMETERS_START(2, 2)
        Z_PARAM_RESOURCE(resource)
        Z_PARAM_LONG(context)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    if (host == NULL) RETURN_LONG(PB_INVALID_CONTEXT);
    pb_status status = pb_host_leave(host->native, (uint64_t)context);
    if (status == PB_OK) {
        zend_hash_index_del(&host->contexts, context);
    }
    RETURN_LONG(status);
}

PHP_FUNCTION(larabind_host_call) {
    zval *resource, *input;
    zend_long context, id;
    ZEND_PARSE_PARAMETERS_START(4, 4)
        Z_PARAM_RESOURCE(resource)
        Z_PARAM_LONG(context)
        Z_PARAM_LONG(id)
        Z_PARAM_ARRAY(input)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    const uint32_t count = zend_hash_num_elements(Z_ARRVAL_P(input));
    if (host == NULL || count > MAX_ARGS || context <= 0 || id <= 0) {
        zend_throw_error(NULL, "Invalid LaraBind host, context, export or argument count");
        RETURN_THROWS();
    }
    pb_value values[MAX_ARGS];
    for (uint32_t i = 0; i < count; ++i) {
        if (!encode(zend_hash_index_find(Z_ARRVAL_P(input), i), &values[i])) {
            zend_throw_error(NULL, "Invalid LaraBind argument");
            RETURN_THROWS();
        }
    }
    pb_output *out = pb_output_new();
    if (out == NULL) {
        zend_throw_error(NULL, "Cannot allocate LaraBind invocation output");
        RETURN_THROWS();
    }
    pb_status status = pb_host_call(host->native, (uint64_t)context, (uint64_t)id, values, count, out);
    if (host->bailed_out) {
        pb_output_free(out);
        zend_bailout();
    }
    if (EG(exception)) {
        pb_output_free(out);
        RETURN_THROWS();
    }
    zend_try {
        array_init_size(return_value, 2);
        add_next_index_long(return_value, status);
        zval payload;
        if (status == PB_OK) {
            decode(pb_output_value(out), &payload);
        } else {
            array_init_size(&payload, 3);
            for (uint32_t i = 0; i < 3; ++i) {
                size_t length;
                const uint8_t *field = pb_output_error(out, i, &length);
                if (field != NULL) add_next_index_stringl(&payload, (const char *)field, length);
                else if (i == 0) add_next_index_string(&payload, "host");
                else if (i == 1) add_next_index_string(&payload, "ABI_STATUS");
                else add_next_index_str(&payload, strpprintf(0, "Invoke failed with ABI status %u", status));
            }
        }
        add_next_index_zval(return_value, &payload);
        if (status != PB_OK) {
            zval path;
            array_init(&path);
            for (uint32_t i = 0; i < 32; ++i) {
                uint64_t frame = pb_output_frame(out, i);
                if (!frame || frame > ZEND_LONG_MAX) break;
                add_next_index_long(&path, (zend_long)frame);
            }
            add_next_index_zval(return_value, &path);
        }
    } zend_catch {
        pb_output_free(out);
        zend_bailout();
    } zend_end_try();
    pb_output_free(out);
}

PHP_FUNCTION(larabind_host_handle) {
    zval *resource;
    zend_long context, operation, owner, type, token;
    ZEND_PARSE_PARAMETERS_START(6, 6)
        Z_PARAM_RESOURCE(resource)
        Z_PARAM_LONG(context)
        Z_PARAM_LONG(operation)
        Z_PARAM_LONG(owner)
        Z_PARAM_LONG(type)
        Z_PARAM_LONG(token)
    ZEND_PARSE_PARAMETERS_END();
    extension_host *host = fetch_host(resource);
    uint64_t id = (uint64_t)token;
    pb_status status = PB_INVALID_ARGUMENT;
    if (host != NULL && context > 0 && operation >= 0 && operation <= PB_HANDLE_RELEASE
        && owner > 0 && owner <= UINT32_MAX && type > 0 && type <= UINT32_MAX && token >= 0) {
        status = pb_host_handle(host->native, (uint64_t)context, (uint32_t)operation,
            (uint32_t)owner, (uint32_t)type, &id);
    }
    array_init_size(return_value, 2);
    add_next_index_long(return_value, status);
    add_next_index_long(return_value, (zend_long)id);
}

ZEND_BEGIN_ARG_INFO_EX(handle_args, 0, 0, 6)
    ZEND_ARG_INFO(0, host)
    ZEND_ARG_TYPE_INFO(0, context, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, operation, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, owner, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, type, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, token, IS_LONG, 0)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(no_args, 0, 0, 0)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(host_arg, 0, 0, 1)
    ZEND_ARG_INFO(0, host)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(signature_args, 0, 0, 4)
    ZEND_ARG_INFO(0, host)
    ZEND_ARG_TYPE_INFO(0, id, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, tags, IS_STRING, 0)
    ZEND_ARG_TYPE_INFO(0, result, IS_LONG, 0)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(load_args, 0, 0, 2)
    ZEND_ARG_INFO(0, host)
    ZEND_ARG_TYPE_INFO(0, path, IS_STRING, 0)
    ZEND_ARG_TYPE_INFO(0, digest, IS_STRING, 0)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(register_args, 0, 0, 6)
    ZEND_ARG_INFO(0, host)
    ZEND_ARG_TYPE_INFO(0, id, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, name, IS_STRING, 0)
    ZEND_ARG_TYPE_INFO(0, signature, IS_ARRAY, 0)
    ZEND_ARG_TYPE_INFO(0, result, IS_LONG, 0)
    ZEND_ARG_CALLABLE_INFO(0, callback, 0)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(leave_args, 0, 0, 2)
    ZEND_ARG_INFO(0, host)
    ZEND_ARG_TYPE_INFO(0, context, IS_LONG, 0)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(call_args, 0, 0, 4)
    ZEND_ARG_INFO(0, host)
    ZEND_ARG_TYPE_INFO(0, context, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, id, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, args, IS_ARRAY, 0)
ZEND_END_ARG_INFO()

static const zend_function_entry functions[] = {
    PHP_FE(larabind_host_open, no_args)
    PHP_FALIAS(polybind_host_open, larabind_host_open, no_args)
    PHP_FE(larabind_host_close, host_arg)
    PHP_FALIAS(polybind_host_close, larabind_host_close, host_arg)
    PHP_FE(larabind_host_check_signature, signature_args)
    PHP_FE(larabind_host_load, load_args)
    PHP_FALIAS(polybind_host_load, larabind_host_load, load_args)
    PHP_FE(larabind_host_register, register_args)
    PHP_FALIAS(polybind_host_register, larabind_host_register, register_args)
    PHP_FE(larabind_host_enter, host_arg)
    PHP_FALIAS(polybind_host_enter, larabind_host_enter, host_arg)
    PHP_FE(larabind_host_handle, handle_args)
    PHP_FALIAS(polybind_host_handle, larabind_host_handle, handle_args)
    PHP_FE(larabind_host_leave, leave_args)
    PHP_FALIAS(polybind_host_leave, larabind_host_leave, leave_args)
    PHP_FE(larabind_host_call, call_args)
    PHP_FALIAS(polybind_host_call, larabind_host_call, call_args)
    PHP_FE_END
};

PHP_MINIT_FUNCTION(larabind) {
    if (sizeof(zend_long) < sizeof(int64_t)) return FAILURE;
#ifdef ZTS
    return FAILURE;
#endif
    host_resource = zend_register_list_destructors_ex(release_host, NULL, "LaraBind host", module_number);
    return SUCCESS;
}

zend_module_entry larabind_module_entry = {
    STANDARD_MODULE_HEADER,
    "larabind", functions, PHP_MINIT(larabind), NULL, NULL, NULL, NULL,
    "0.1.0-dev", STANDARD_MODULE_PROPERTIES
};
ZEND_GET_MODULE(larabind)
