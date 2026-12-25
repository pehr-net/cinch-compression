/* liblz4's side of lz4/count.cinch: count MODE TIMES FILE, one LZ4_compress_default or
 * LZ4_decompress_safe a time into a new buffer, as the others allocate theirs. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lz4.h"

int main(int argc, char **argv) {
    if (argc != 4) return 64;
    FILE *f = fopen(argv[3], "rb");
    if (!f) return 2;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    rewind(f);
    char *in = malloc(n);
    if (!in || fread(in, 1, n, f) != (size_t)n) return 2;
    fclose(f);
    long last = 0;
    for (int i = atoi(argv[2]); i > 0; i--) {
        if (!strcmp(argv[1], "compress")) {
            int room = LZ4_compressBound(n);
            char *out = malloc(room);
            last = LZ4_compress_default(in, out, n, room);
            free(out);
        } else {
            long long size;
            memcpy(&size, in, 8);
            char *out = malloc(size);
            last = LZ4_decompress_safe(in + 8, out, n - 8, size);
            free(out);
        }
    }
    printf("%ld\n", last);
    return 0;
}
