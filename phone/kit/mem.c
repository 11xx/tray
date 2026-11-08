/* The memory functions the compiler may call in a freestanding module.
 *
 * Built with -mbulk-memory, the copy and fill builtins lower to the
 * memory.copy and memory.fill instructions, which handle any length and,
 * for memory.copy, overlapping ranges; so they never call back here. */

#include <stddef.h>

void *memcpy(void *restrict to, const void *restrict from, size_t n) {
    __builtin_memcpy(to, from, n);
    return to;
}

void *memmove(void *to, const void *from, size_t n) {
    __builtin_memmove(to, from, n);
    return to;
}

void *memset(void *to, int byte, size_t n) {
    __builtin_memset(to, byte, n);
    return to;
}

int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *x = a, *y = b;
    for (size_t i = 0; i < n; i++) {
        if (x[i] != y[i]) {
            return x[i] - y[i];
        }
    }
    return 0;
}
