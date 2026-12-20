package main

/*
#include "bridge.h"
*/
import "C"

import (
	"context"
	"math"
	"unsafe"

	"larabind.local/go-adapter/binding"

	bindings "larabind.local/binding-fixture/generated/imports"
)

func generatedExport(_ uint64, _ []scalar, _ scopedCaller) (scalar, bool, error) { return scalar{}, false, nil }

//export pb_client_probe
func pb_client_probe(state unsafe.Pointer, engine *C.pb_engine, scope C.uint64_t,
	sink unsafe.Pointer, emit C.pb_emit_value, failure C.pb_emit_error) (status C.pb_status) {
	defer func() {
		if recover() != nil {
			status = C.pb_go_panic(sink, failure)
		}
	}()
	client := bindings.New(BindingCall{state: state, engine: engine, scope: scope})
	var frames []string
	if err := client.StreamItems(context.Background(), 6, 3, func(item []byte) error {
		frames = append(frames, string(item))
		return nil
	}); err != nil || len(frames) != 3 || frames[0] != "" || frames[1] != "a\x00b" || frames[2] != "end" {
		return C.PB_EXECUTION_FAILED
	}
	ctx, cancel := context.WithCancel(context.Background())
	if err := client.StreamItems(ctx, 6, 3, func(item []byte) error { cancel(); return nil }); err != context.Canceled {
		return C.PB_EXECUTION_FAILED
	}
	if err := client.StreamItems(context.Background(), 6, 2, func([]byte) error { return nil }); err == nil {
		return C.PB_EXECUTION_FAILED
	}
	_, err := client.Php_Demo_Fails()
	failed, ok := err.(*binding.Failure)
	if !ok || failed.Status != 7 || failed.Language != "php" || failed.Code != "CALLBACK_EXCEPTION" {
		return C.PB_EXECUTION_FAILED
	}
	if got, err := client.PhpMathService().Instance(2); err != nil || got != 42 {
		return C.PB_EXECUTION_FAILED
	}
	for _, invoke := range []func(map[string]string) (map[string]string, error){client.Php_Demo_TextMap, client.Rust_demo_text_map} {
		got, err := invoke(map[string]string{"é": "a\x00b", "01": "z"})
		if err != nil || len(got) != 2 || got["é"] != "a\x00b" || got["01"] != "z" {
			return C.PB_EXECUTION_FAILED
		}
	}
	for _, invoke := range []func(*string) (*string, error){client.Php_Demo_MaybeText, client.Rust_demo_maybe_text} {
		if got, err := invoke(nil); err != nil || got != nil {
			return C.PB_EXECUTION_FAILED
		}
		for _, text := range []string{"", "café\x00text"} {
			if got, err := invoke(&text); err != nil || got == nil || *got != text {
				return C.PB_EXECUTION_FAILED
			}
		}
	}
	limit := int64(math.MinInt64)
	optional, err := client.Php_Demo_MathService_Optional(&limit)
	if err != nil || optional == nil || *optional != limit {
		return C.PB_EXECUTION_FAILED
	}
	list, err := client.RustDemo().Reverse([]int64{math.MaxInt64, -1})
	if err != nil || len(list) != 2 || list[0] != -1 || list[1] != math.MaxInt64 {
		return C.PB_EXECUTION_FAILED
	}
	for _, call := range []func([]string) ([]string, error){client.Php_Demo_TextList, client.Rust_demo_text_list} {
		text, err := call([]string{"", "café", "a\x00b"})
		if err != nil || len(text) != 3 || text[0] != "" || text[1] != "café" || text[2] != "a\x00b" {
			return C.PB_EXECUTION_FAILED
		}
	}
	first, err := client.Php_Demo_Add(18, 20)
	if err != nil {
		return C.PB_EXECUTION_FAILED
	}
	result, err := client.Rust_demo_add(first, 4)
	if err != nil {
		return C.PB_EXECUTION_FAILED
	}
	return C.pb_go_emit_i64(sink, emit, C.int64_t(result))
}
