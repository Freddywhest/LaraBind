#ifndef LARABIND_MODULE_H
#define LARABIND_MODULE_H

#include "larabind.h"

/* The host owns this immutable table for the life of the loaded module. */
typedef struct pb_module_api {
    uint32_t abi_major;
    uint32_t abi_minor;
    size_t struct_size;
    __typeof__(&pb_register_module) register_module;
    __typeof__(&pb_invoke) invoke;
    __typeof__(&pb_handle_op) handle_op;
    __typeof__(&pb_handle_new_owned) handle_new_owned;
} pb_module_api;

typedef pb_status (*pb_module_entry)(pb_engine *, const pb_module_api *);

#endif
