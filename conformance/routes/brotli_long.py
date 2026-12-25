"""Write Brotli's long route inputs: over a million bytes each in the format's smallest steps, so
that a loop which keeps stack for every step ends the process on a 2 MiB stack.

    python3 conformance/routes/brotli_long.py        # writes conformance/routes/brotli-long-*.bin

Written by hand from RFC 7932, whose sections the comments name; the output is the same at every
run. `made` says what each unpacks to, and brotli/conformance.py holds that against both judges.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS, BLOCKS = 200_000, 150_000


class Bits:
    def __init__(self):
        self.out, self.acc, self.n = bytearray(), 0, 0

    def put(self, v, n):
        self.acc |= v << self.n
        self.n += n
        while self.n >= 8:
            self.out.append(self.acc & 255)
            self.acc >>= 8
            self.n -= 8

    def align(self):
        self.put(0, -self.n % 8)


def simple(w, symbols, bits):
    """A prefix code of one, two or four symbols, in rising order (section 3.4): codes of 0, 1 or 2 bits."""
    w.put(1, 2)
    w.put(len(symbols) - 1, 2)
    for s in symbols:
        w.put(s, bits)
    if len(symbols) == 4:
        w.put(0, 1)


def header(w, size, stored=False):
    """A meta-block that is not the last, of `size` bytes (section 9.2)."""
    nibbles = max(4, ((size - 1).bit_length() + 3) // 4)  # no more than it needs
    w.put(0, 1)
    w.put(nibbles - 4, 2)
    w.put(size - 1, 4 * nibbles)
    w.put(stored, 1)


# Insert-and-copy symbols that send a distance: one literal, then a copy of 2 bytes or of 3 (section 5).
TWO, THREE = 2 << 6 | 1 << 3 | 0, 2 << 6 | 1 << 3 | 1


def commands(w, n, switching):
    """`n` commands, each a literal of four and 2 or 3 bytes from one back; with `switching`, two block
    types of each category and a switch before every element but the first."""
    text = b''.join(bytes([97 + i % 4]) * (3 + i % 2) for i in range(n))
    header(w, len(text))
    for _ in range(3):  # literals, commands, distances
        if switching:
            w.put(1, 4)              # two block types
            simple(w, [1], 2)        # every switch to the next type
            simple(w, [0], 5)        # and every count 1 to 4,
            w.put(0, 2)              # here 1
        else:
            w.put(0, 1)
    w.put(0, 6)                      # no postfix bits, no direct distances
    w.put(0, 4 if switching else 2)  # context modes
    w.put(0, 2)                      # one literal code, one distance code
    simple(w, [97, 98, 99, 100], 8)
    for _ in range(2 if switching else 1):
        simple(w, [TWO, THREE], 10)
    simple(w, [16], 6)
    literal = [0, 2, 1, 3]           # two-bit codes, their high bit first
    for i in range(n):
        again = 2 if switching and i else 0
        w.put(0, again)              # the count after each switch, 1
        w.put(i % 2, 1)
        w.put(0, again)
        w.put(literal[i % 4], 2)
        w.put(0, again)
        w.put(0, 1)                  # distance code 16 and its extra bit: 1
    return text


def tiny(w, i):
    """A meta-block of four bytes: stored, or one command with every code of a single symbol."""
    c = 97 + i % 26
    header(w, 4, stored=i % 2 == 0)
    if i % 2 == 0:
        w.align()
        for k in range(4):
            w.put(c + k, 8)
        return bytes(range(c, c + 4))
    w.put(0, 3 + 6 + 2 + 2)
    simple(w, [c], 8)
    simple(w, [THREE], 10)
    simple(w, [16], 6)
    w.put(0, 1)
    return bytes([c]) * 4


def stream(fill):
    w = Bits()
    w.put(0, 1)  # a window of 64 KiB
    text = fill(w)
    w.put(3, 2)  # last, and empty
    w.align()
    return bytes(w.out), text


def made():
    """Each file's name, its bytes, and what it unpacks to."""
    yield 'brotli-long-steps', *stream(lambda w: commands(w, STEPS, switching=False) + commands(w, STEPS, switching=True))
    yield 'brotli-long-blocks', *stream(lambda w: b''.join(tiny(w, i) for i in range(BLOCKS)))


if __name__ == '__main__':
    for name, data, _ in made():
        (HERE / f'{name}.bin').write_bytes(data)
        sys.stdout.write(f'{name}.bin {len(data)}\n')
