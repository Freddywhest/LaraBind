#include "larabind.h"

#if defined(__cplusplus)
#define PB_ASSERT static_assert
#else
#define PB_ASSERT _Static_assert
#endif

PB_ASSERT(sizeof(pb_status) == 4, "status is a fixed-width word");
PB_ASSERT(sizeof(pb_context_id) == 8, "context ID is a fixed-width word");
PB_ASSERT(sizeof(pb_export_id) == 8, "export ID is a fixed-width word");
PB_ASSERT(sizeof(double) == 8, "baseline ABI requires a 64-bit double");
PB_ASSERT(offsetof(pb_value, reserved) == 4, "value tag header layout");
PB_ASSERT(offsetof(pb_value, payload) == 8, "value union alignment");
PB_ASSERT(offsetof(pb_module, state) == 16, "module version header layout");
