#pragma once

// TIP runs inside other applications. No keystroke diagnostics in any build.
#ifdef SUZU_TIP_DIAG
#undef SUZU_TIP_DIAG
#endif
#define SUZU_DIAG(...) ((void)0)
