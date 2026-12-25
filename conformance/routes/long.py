"""Write the long inputs of the route cases: about a million bytes each, in the smallest steps the
format has, so that a loop which keeps stack for every step ends the process on a 2 MiB stack.

    python3 conformance/routes/long.py        # writes conformance/routes/long-*.bin

Streams are written by hand, so they need no compressor to choose small steps, except where a
format has to fit its codes to the data (bzip2, and zstd-codes). What each unpacks to is `text`,
said by its writer here, and held against zlib, libzstd, libbzip2, liblz4 and libsnappy when the
cases were made. The output does not change from run to run, but for the bzip2 and zstd-codes
files, which follow the libraries' versions.
"""

import bz2
import random
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
N = 1_000_000


def text():
    """Compressor input: words of four bytes from sixteen, a byte between, so matches stay short."""
    rng = random.Random(16)
    words = [rng.randbytes(4) for _ in range(16)]
    return b''.join(rng.choice(words) + bytes([rng.randrange(97, 101)]) for _ in range(N // 5))


def runs(n, kinds=26):
    """`n` steps of one new byte and that byte four times again."""
    return b''.join(bytes([97 + i % kinds]) * 5 for i in range(n))


def varint(n):
    out = b''
    while n > 127:
        out += bytes([n & 127 | 128])
        n >>= 7
    return out + bytes([n])


def snappy_elements(n):
    # A literal of one byte, then a copy of four from one back.
    return b''.join(bytes([0, 97 + i % 26, 1, 1]) for i in range(n))


def snappy_block():
    return varint(N) + snappy_elements(N // 5)


def crc32c(data):
    c = 0xFFFFFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = c >> 1 ^ (0x82F63B78 if c & 1 else 0)
    c ^= 0xFFFFFFFF
    return ((c >> 15 | c << 17) + 0xA282EAD8) & 0xFFFFFFFF


def snappy_frame():
    """Chunks of twenty bytes, compressed and plain by turns."""
    raw = runs(4)
    check = struct.pack('<I', crc32c(raw))
    packed = check + varint(20) + snappy_elements(4)
    plain = check + raw
    pair = b'\0' + len(packed).to_bytes(3, 'little') + packed + b'\1' + len(plain).to_bytes(3, 'little') + plain
    return b'\xff\6\0\0sNaPpY' + pair * (N // 40)


def lz4_block():
    # Each sequence a literal and a match of four from one back; five literals end the block.
    return b''.join(bytes([16, 97 + i % 26, 1, 0]) for i in range(N // 5)) + b'\x50hello'


def lz4_frame():
    """Blocks of two sequences and the five literals that must end one."""
    block = bytes([16, 97, 1, 0, 16, 98, 1, 0]) + b'\x50hello'
    return b'\x04\x22\x4d\x18\x60\x40\x82' + (struct.pack('<I', len(block)) + block) * (N // 15) + bytes(4)


class Bits:
    """DEFLATE's bit order: numbers from their low bit, Huffman codes from their high one."""

    def __init__(self):
        self.out, self.acc, self.n = bytearray(), 0, 0

    def low(self, v, n):
        self.acc |= v << self.n
        self.n += n
        while self.n >= 8:
            self.out.append(self.acc & 255)
            self.acc >>= 8
            self.n -= 8

    def code(self, v, n):
        self.low(int(f'{v:0{n}b}'[::-1], 2), n)

    def done(self):
        if self.n:
            self.low(0, 8 - self.n)
        return bytes(self.out)


def deflate(blocks, runs_each):
    """Fixed-code blocks, each `runs_each` times a literal and the shortest match, 3 from 1 back."""
    b = Bits()
    for k in range(blocks):
        b.low(k == blocks - 1, 1)
        b.low(1, 2)
        for i in range(runs_each):
            b.code(0x30 + 97 + i, 8)
            b.code(1, 7)
            b.code(0, 5)
        b.code(0, 7)
    return b.done(), b''.join(bytes([97 + i]) * 4 for i in range(runs_each)) * blocks


def gzip_members():
    raw, out = deflate(1, 5)
    member = b'\x1f\x8b\x08\0\0\0\0\0\0\xff' + raw + struct.pack('<II', zlib.crc32(out), len(out))
    return member * (N // len(out)), out * (N // len(out))


def zstd_frames():
    """Frames of ten blocks, each of a hundred sequences: one literal, then three bytes from one back."""
    lits = bytes(97 + i % 26 for i in range(100))
    # Raw literals, a two-byte header; a hundred sequences; one symbol to each table (literal
    # length 1, offset value 1, match length 3), so the bit stream is its closing 1 alone.
    body = struct.pack('<H', 100 << 4 | 4) + lits + bytes([100, 0x54, 1, 0, 0, 1])
    blocks = b''.join((len(body) << 3 | 4 | (k == 9)).to_bytes(3, 'little') + body for k in range(10))
    frame = b'\x28\xb5\x2f\xfd\0' + bytes([17 - 10 << 3]) + blocks
    return frame * (N // 4000), b''.join(bytes([c]) * 4 for c in lits) * 10 * (N // 4000)


def made():
    """Each file's name, its bytes, and what it unpacks to."""
    raw = text()
    yield 'long-text', raw, None
    yield 'long-snappy-block', snappy_block(), runs(N // 5)
    yield 'long-snappy-frame', snappy_frame(), runs(4) * (N // 20)
    yield 'long-lz4-block', lz4_block(), runs(N // 5) + b'hello'
    yield 'long-lz4-frame', lz4_frame(), b'aaaaabbbbbhello' * (N // 15)
    stream, out = deflate(N // 40, 10)
    yield 'long-raw', stream, out
    yield 'long-zlib', b'\x78\x01' + stream + struct.pack('>I', zlib.adler32(out)), out
    yield 'long-gzip', *gzip_members()
    yield 'long-zstd', *zstd_frames()
    yield 'long-bzip2', bz2.compress(raw, 1), raw
    yield 'long-bzip2-streams', bz2.compress(raw[:200], 1) * (N // 200), raw[:200] * (N // 200)
    from compression import zstd  # noqa: PLC0415 -- Python 3.14's, for these two files alone
    words = zstd.ZstdDict((HERE / 'zstd-dictionary-dictionary.bin').read_bytes())
    yield 'long-zstd-codes', zstd.compress(raw, 1), raw
    yield 'long-zstd-dictionary', zstd.compress(raw, 1, zstd_dict=words), raw


if __name__ == '__main__':
    for name, data, _ in made():
        (HERE / f'{name}.bin').write_bytes(data)
        sys.stdout.write(f'{name}.bin {len(data)}\n')
