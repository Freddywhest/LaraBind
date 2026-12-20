package main

/*
#include "larabind_go.h"
pb_status pb_reader_new(void *, pb_engine *, uint64_t, uint64_t *);
*/
import "C"

import (
	"io"
	"larabind.local/go-adapter/objectstore"
	"larabind.local/go-adapter/stream"
	"unsafe"
)

type repeated byte

func (b repeated) Read(dst []byte) (int, error) {
	for i := range dst {
		dst[i] = byte(b)
	}
	return len(dst), nil
}

var readers objectstore.Store[*stream.Reader]

//export pb_fixture_reader_drop
func pb_fixture_reader_drop(token C.uint64_t) {
	readers.Delete(uint64(token))
}

func dispatchReader(op int, state unsafe.Pointer, engine *C.pb_engine, context C.uint64_t,
	args *C.pb_value, sink unsafe.Pointer, emit C.pb_emit_value, failure C.pb_emit_error) C.pb_status {
	var token C.uint64_t
	switch op {
	case readerRust:
		return C.pb_go_forward(state, engine, context, 201, args, 1, sink, emit, failure)
	case readerPHP:
		return C.pb_go_forward(state, engine, context, 221, args, 1, sink, emit, failure)
	case readerCount:
		return C.pb_go_emit_i64(sink, emit, C.int64_t(readers.Len()))
	case readerOpen:
		size := int64(C.pb_go_read_i64(args))
		if size < 0 {
			return C.PB_INVALID_ARGUMENT
		}
		if rc := C.pb_reader_new(state, engine, context, &token); rc != C.PB_OK {
			return rc
		}
		source := stream.New(io.NopCloser(io.LimitReader(repeated(0xab), size)))
		if !readers.InsertOwned(uint64(token), source, func(r **stream.Reader) { (*r).Close() }) {
			source.Close()
			C.pb_go_handle_op(state, engine, context, C.PB_HANDLE_RELEASE, 3, 3, &token)
			return C.PB_INTERNAL_ERROR
		}
		rc := C.pb_go_emit_handle(sink, emit, token)
		if rc != C.PB_OK {
			C.pb_go_handle_op(state, engine, context, C.PB_HANDLE_RELEASE, 3, 3, &token)
		}
		return rc
	}
	token = C.pb_go_read_handle(args)
	action := C.uint32_t(C.PB_HANDLE_CHECK)
	if op == readerClose {
		action = C.PB_HANDLE_RELEASE
	}
	if rc := C.pb_go_handle_op(state, engine, context, action, 3, 3, &token); rc != C.PB_OK {
		return rc
	}
	if op == readerClose {
		return C.pb_go_emit_i64(sink, emit, 1)
	}
	var frame []byte
	var err error
	if !readers.With(uint64(token), func(r **stream.Reader) { frame, err = (*r).Pull() }) {
		return C.PB_INVALID_HANDLE
	}
	if err != nil {
		return C.PB_EXECUTION_FAILED
	}
	return C.pb_go_emit_bytes(sink, emit, (*C.uint8_t)(&frame[0]), C.size_t(len(frame)))
}
