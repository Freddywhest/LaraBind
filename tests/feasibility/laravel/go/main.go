package main

/*
#cgo CFLAGS: -I${SRCDIR}/../../../../include -I${SRCDIR}/../../../../adapters/go
#include <stdlib.h>
#include "larabind_go.h"

static inline pb_span text_span(const pb_value *value) {
    return value->payload.span;
}

static inline pb_status emit_text(void *sink, pb_emit_value emit, const void *text, size_t len) {
    pb_value value = {.tag = PB_TEXT, .payload.span = {text, len}};
    return emit(sink, &value);
}
*/
import "C"

import (
	"os"
	"unsafe"

	"go.laravel.com/str"
)

//export framework_slug
func framework_slug(args *C.pb_value, count C.size_t, sink unsafe.Pointer,
	emit C.pb_emit_value, failure C.pb_emit_error) (status C.pb_status) {
	defer func() {
		if recover() != nil {
			status = C.pb_go_panic(sink, failure)
		}
	}()
	if count != 2 || args == nil {
		return C.PB_INVALID_ARGUMENT
	}
	values := unsafe.Slice(args, 2)
	if int64(C.pb_go_read_i64(&values[1])) != int64(os.Getpid()) {
		return C.PB_INVALID_ARGUMENT
	}
	span := C.text_span(&values[0])
	input := ""
	if span.len != 0 {
		input = C.GoStringN((*C.char)(unsafe.Pointer(span.data)), C.int(span.len))
	}
	slug := str.Slug(input)
	data := C.CBytes([]byte(slug))
	defer C.free(data)
	return C.emit_text(sink, emit, data, C.size_t(len(slug)))
}

func main() {}
