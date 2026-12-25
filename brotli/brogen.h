/* What yeast's stream writer brogen.cc leaves to its author's system, for the C++ library here;
   steps/brotli-conformance.sh includes it ahead of that file, which stays as its pin has it.
   Its own function `complex` meets std::complex under `using namespace std`, so once the library's
   headers are in, the name is another. */
#include <algorithm>
#include <iostream>
#include <limits>
#include <map>
#include <string>
#include <vector>
#include <ctype.h>

/* BSD's: a hexadecimal digit's value, 0 for anything else. */
static inline int digittoint(int c) {
    return isdigit(c) ? c - '0' : isxdigit(c) ? tolower(c) - 'a' + 10 : 0;
}
#define complex brogen_complex
