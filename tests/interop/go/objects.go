package main

/*
#include "larabind_go.h"

pb_status pb_fixture_go_new(void *state, pb_engine *engine, uint64_t context, uint64_t *token);
*/
import "C"

import (
	"math"
	"runtime"
	"sync/atomic"
	"unsafe"

	"larabind.local/go-adapter/objectstore"
)

type counter struct {
	value int64
}

var goObjects objectstore.Store[counter]
var goDrops atomic.Int64

//export pb_fixture_go_drop
func pb_fixture_go_drop(token C.uint64_t) {
	goObjects.Delete(uint64(token))
}

func dispatchStore(op int, state unsafe.Pointer, engine *C.pb_engine, context C.uint64_t,
	args *C.pb_value, sink unsafe.Pointer, emit C.pb_emit_value, failure C.pb_emit_error) C.pb_status {
	switch op {
	case storeCount:
		return C.pb_go_emit_i64(sink, emit, C.int64_t(goObjects.Len()))
	case storeDrops:
		return C.pb_go_emit_i64(sink, emit, C.int64_t(goDrops.Load()))
	case storeNew, storeFailAfterNew:
		var value int64
		if op == storeNew {
			value = int64(C.pb_go_read_i64(args))
		}
		var token C.uint64_t
		if status := C.pb_fixture_go_new(state, engine, context, &token); status != C.PB_OK {
			return status
		}
		if !goObjects.InsertOwned(uint64(token), counter{value: value}, func(*counter) { goDrops.Add(1) }) {
			C.pb_go_handle_op(state, engine, context, C.PB_HANDLE_RELEASE, 3, 1, &token)
			return C.PB_INTERNAL_ERROR
		}
		if op == storeFailAfterNew {
			return C.PB_EXECUTION_FAILED
		}
		status := C.pb_go_emit_handle(sink, emit, token)
		if status != C.PB_OK {
			C.pb_go_handle_op(state, engine, context, C.PB_HANDLE_RELEASE, 3, 1, &token)
		}
		return status
	case storeForwardRust:
		return C.pb_go_forward(state, engine, context, 101, args, 1, sink, emit, failure)
	}

	token := C.pb_go_read_handle(args)
	action := C.uint32_t(C.PB_HANDLE_CHECK)
	kind := C.uint32_t(1)
	switch op {
	case storeRetain:
		action = C.PB_HANDLE_RETAIN
	case storeRelease:
		action = C.PB_HANDLE_RELEASE
	case storeWrongType:
		kind = 2
	}
	if status := C.pb_go_handle_op(state, engine, context, action, 3, kind, &token); status != C.PB_OK {
		return status
	}
	if op == storeMutate {
		runtime.GC()
		var result int64
		if !goObjects.With(uint64(token), func(value *counter) {
			if value.value < math.MaxInt64 {
				value.value++
			}
			result = value.value
		}) {
			return C.PB_INVALID_HANDLE
		}
		return C.pb_go_emit_i64(sink, emit, C.int64_t(result))
	}
	return C.pb_go_emit_i64(sink, emit, 1)
}
