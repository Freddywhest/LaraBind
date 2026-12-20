/* Instrument only the C host, after loading system headers so libc macros
 * cannot hide memcpy and the allocator wrappers can call ordinary libc. */
#define _XOPEN_SOURCE 700
#include <stdlib.h>
#include <string.h>

void *pb_test_malloc(size_t);
void *pb_test_calloc(size_t, size_t);
void pb_test_free(void *);
void *pb_test_copy(void *, const void *, size_t);

#undef memcpy
#define memcpy pb_test_copy
#define malloc pb_test_malloc
#define calloc pb_test_calloc
#define free pb_test_free
#include "../../adapters/php/host.c"
