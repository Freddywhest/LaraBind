package main

/*
#include <stdint.h>

typedef int64_t (*php_callback)(int64_t value, int64_t pid);

static inline int64_t invoke_php(php_callback callback, int64_t value, int64_t pid) {
    return callback(value, pid);
}
*/
import "C"

import "os"

//export probe_round_trip
func probe_round_trip(value C.int64_t, callback C.php_callback) C.int64_t {
	return C.invoke_php(callback, value+1, C.int64_t(os.Getpid()))
}

func main() {}
