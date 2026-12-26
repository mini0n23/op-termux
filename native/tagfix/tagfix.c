// OpenCode Termux: disable Bionic's software heap pointer tagging (TBI) for the OpenCode process.
//
// Android 11+ arm64 Bionic (Scudo) tags heap pointers in the top byte (0xb4...). Bun and JavaScriptCore
// assume user-space pointers fit in the low 53/48 bits and zero the top byte, which makes free() abort
// with "Pointer tag ... was truncated" or makes OpenTUI's BigInt pointer guard reject native handles.
//
// Loading this library through LD_PRELOAD runs the constructor before the Bun runtime allocates, which
// turns tagging off for the whole process using Bionic's supported opt-out:
//   Android 12+ (API 31+): mallopt(M_BIONIC_SET_HEAP_TAGGING_LEVEL (-204), M_HEAP_TAGGING_LEVEL_NONE (0))
//   Android 11  (API 30):  android_mallopt(M_SET_HEAP_TAGGING_LEVEL (8), &level(0), sizeof(level))
// Both symbols are resolved with dlsym so the library loads cleanly on older Android releases, where the
// calls are no-ops and tagging does not exist.
#include <dlfcn.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define TAGFIX_M_BIONIC_SET_HEAP_TAGGING_LEVEL (-204)
#define TAGFIX_M_SET_HEAP_TAGGING_LEVEL 8
#define TAGFIX_M_HEAP_TAGGING_LEVEL_NONE 0

__attribute__((constructor)) static void opencode_termux_disable_heap_tagging(void) {
  void *libc = dlopen("libc.so", RTLD_LAZY | RTLD_LOCAL);
  if (!libc) return;

  int (*mallopt_fn)(int, int) = (int (*)(int, int))dlsym(libc, "mallopt");
  if (mallopt_fn) {
    mallopt_fn(TAGFIX_M_BIONIC_SET_HEAP_TAGGING_LEVEL, TAGFIX_M_HEAP_TAGGING_LEVEL_NONE);
  }

  bool (*android_mallopt_fn)(int, void *, size_t) =
      (bool (*)(int, void *, size_t))dlsym(libc, "android_mallopt");
  if (android_mallopt_fn) {
    uint32_t level = TAGFIX_M_HEAP_TAGGING_LEVEL_NONE;
    android_mallopt_fn(TAGFIX_M_SET_HEAP_TAGGING_LEVEL, &level, sizeof(level));
  }
}
