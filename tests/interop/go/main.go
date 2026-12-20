package main

/*
#cgo CFLAGS: -I${SRCDIR}/../../../include -I${SRCDIR}/../../../adapters/go
#include "larabind_go.h"
*/
import "C"

import (
	"math"
	"os"
	"runtime"
	"unsafe"
)

const (
	leaf = iota
	toRust
	toPHP
	nestedError
	binary
	panicProbe
	objectChain
	splitLeaf
	splitToRust
	txWrite
	storeNew
	storeMutate
	storeRetain
	storeRelease
	storeCount
	storeDrops
	storeWrongType
	storeForwardRust
	storeFailAfterNew
	readerOpen
	readerPull
	readerClose
	readerCount
	readerRust
	readerPHP
)

//export pb_go_dispatch
func pb_go_dispatch(op C.int, state unsafe.Pointer, engine *C.pb_engine, context C.uint64_t,
	args *C.pb_value, count C.size_t, sink unsafe.Pointer,
	emit C.pb_emit_value, failure C.pb_emit_error) (status C.pb_status) {
	defer func() {
		if recover() != nil {
			status = C.pb_go_panic(sink, failure)
		}
	}()
	if op >= readerOpen && op <= readerPHP {
		return dispatchReader(int(op), state, engine, context, args, sink, emit, failure)
	}
	if op >= storeNew && op <= storeFailAfterNew {
		return dispatchStore(int(op), state, engine, context, args, sink, emit, failure)
	}
	if op == panicProbe {
		panic("fixture panic")
	}
	if op == txWrite {
		return C.pb_go_forward(state, engine, context, 77, args, count, sink, emit, failure)
	}
	if op == objectChain {
		return C.pb_go_forward(state, engine, context, 7, args, count, sink, emit, failure)
	}
	if op == binary {
		return C.pb_go_emit_value(sink, emit, args)
	}
	if count != 2 || args == nil {
		return C.PB_INVALID_ARGUMENT
	}
	values := unsafe.Slice(args, 2)
	if int64(C.pb_go_read_i64(&values[1])) != int64(os.Getpid()) {
		return C.PB_INVALID_ARGUMENT
	}
	switch op {
	case leaf:
		number := int64(C.pb_go_read_i64(&values[0]))
		if number > math.MaxInt64-1000 {
			return C.PB_INVALID_ARGUMENT
		}
		return C.pb_go_emit_i64(sink, emit, C.int64_t(number+1000))
	case splitLeaf:
		runtime.GC()
		number := int64(C.pb_go_read_i64(&values[0]))
		if number > math.MaxInt64-400 {
			return C.PB_INVALID_ARGUMENT
		}
		return C.pb_go_emit_i64(sink, emit, C.int64_t(number+400))
	case splitToRust:
		return C.pb_go_forward(state, engine, context, 30, args, count, sink, emit, failure)
	case toRust:
		return C.pb_go_forward(state, engine, context, 10, args, count, sink, emit, failure)
	case toPHP:
		return C.pb_go_forward(state, engine, context, 1, args, count, sink, emit, failure)
	case nestedError:
		return C.pb_go_forward(state, engine, context, 2, args, count, sink, emit, failure)
	default:
		return C.PB_UNKNOWN_EXPORT
	}
}

func main() {}
