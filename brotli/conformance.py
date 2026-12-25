"""The conformance run of brotli/decompress, judged by two decoders that share no code.

    python3 -I brotli/conformance.py CLI JUDGE GOOGLE ADLER CORPUS WORK [--result PATH]

CLI is brotli/cli.cinch built; JUDGE a directory with google/brotli as libbrotli.so, Mark Adler's
yeast as libyeast.so and his stream writer brogen, each built from its pin (upstream.json,
steps/brotli-conformance.sh); GOOGLE and ADLER those checkouts, whose test files are read in place;
CORPUS the Silesia files directory; WORK a directory this run fills with the files it hands CLI (a
cache: tagged, replaced on every run). Runs on the VM, in the build sandbox, through the porting
kit's `brotli-conformance` step.

Every case is a stream, the mode CLI reads it in, and the verdict expected: `ok` with the output's
length and CRC-32, `refused` with google/brotli's name for the fault, `truncated`, or `limit`. The
verdict is google/brotli's. yeast must accept the same streams (but see UNCHECKED) and give the same bytes, and where
the bytes are known beforehand both must give those. Where google/brotli stops reading at the end
of the stream, bytes after it are expected to be refused (`TRAILING`).

google/brotli has two names for a command that passes the end of its meta-block, BLOCK_LENGTH_1 when
it finds out while writing its buffer and BLOCK_LENGTH_2 at the end of the meta-block. The decoder
here has the second alone, and both are expected as that.

  c1. shipped: google/brotli's test files; yeast's good and bad streams; this repository's cases
      for the Rust and Python calls (conformance/routes), whose answers must be the judges'.
  c2. encoded: corpus slices, random bytes, runs and empty input by google/brotli's encoder at
      qualities 0 to 11, windows of 10 to 24 bits, and its text and font modes.
  c3. written: streams this file writes at random (`Writer`), using what encoders seldom do: 1 to
      256 block types and codes in each category, any context map and mode, codes of up to 15
      bits, every postfix and direct distance, metadata, stored blocks.
  c4. words: every word of the dictionary, and every transform on words of every length.
  c5. truncated: every prefix of small streams.
  c6. changed: each byte of small streams changed in turn, three ways, and bits flipped at random
      in c3's.
  c7. trailing: bytes after the last.
  c8. limit: 65536 and 65537 bytes of output, and 64 MiB, read with the 65536-byte cap; 0 to 40
      bytes read with a cap of 7, less than the least buffer the decoder makes.

`tables`, first of all, holds the program's constant tables against the RFC's CRC-32s. The run
fails if a fault in NAMES was never expected of any stream.
"""

import collections
import ctypes
import hashlib
import json
import random
import subprocess
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'steps'))
import tables
from cases import Run, ok

SHIPPED = [45, 6, 25]  # google/brotli's test files, yeast's good and bad streams, at their pins
LIMIT, TRUNCATED, TRAILING = ('limit',), ('truncated',), ('refused', 'TRAILING')
# BLOCK_SWITCH, more than 16,777,216 commands in one block, needs a stream past 20 MB.
NAMES = ('EXUBERANT_NIBBLE', 'RESERVED', 'EXUBERANT_META_NIBBLE', 'SIMPLE_HUFFMAN_ALPHABET', 'SIMPLE_HUFFMAN_SAME', 'CL_SPACE',
         'HUFFMAN_SPACE', 'CONTEXT_MAP_REPEAT', 'BLOCK_LENGTH_2', 'TRANSFORM', 'DICTIONARY', 'WINDOW_BITS', 'PADDING_1', 'PADDING_2',
         'DISTANCE', 'TRAILING')


class Google:
    """google/brotli through ctypes: its decoder's verdict on a stream, and its encoder."""

    def __init__(self, judge):
        lib = self.lib = ctypes.CDLL(str(judge / 'libbrotli.so'))
        lib.BrotliDecoderCreateInstance.restype = ctypes.c_void_p
        lib.BrotliDecoderCreateInstance.argtypes = [ctypes.c_void_p] * 3
        lib.BrotliDecoderDestroyInstance.argtypes = [ctypes.c_void_p]
        lib.BrotliDecoderGetErrorCode.argtypes = [ctypes.c_void_p]
        lib.BrotliDecoderErrorString.restype = ctypes.c_char_p
        lib.BrotliDecoderDecompressStream.argtypes = [ctypes.c_void_p] * 6
        lib.BrotliEncoderCompress.argtypes = [ctypes.c_int] * 3 + [ctypes.c_size_t, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_char_p]
        lib.BrotliEncoderMaxCompressedSize.restype = ctypes.c_size_t
        lib.BrotliEncoderMaxCompressedSize.argtypes = [ctypes.c_size_t]
        self.room = ctypes.create_string_buffer(1 << 20)

    def decode(self, data):
        """The verdict on `data`, and the output."""
        lib, out = self.lib, bytearray()
        held = ctypes.create_string_buffer(data, len(data) or 1)
        left, at = ctypes.c_size_t(len(data)), ctypes.c_void_p(ctypes.addressof(held))
        s = lib.BrotliDecoderCreateInstance(None, None, None)
        try:
            while True:
                free, to = ctypes.c_size_t(len(self.room)), ctypes.c_void_p(ctypes.addressof(self.room))
                r = lib.BrotliDecoderDecompressStream(s, ctypes.byref(left), ctypes.byref(at), ctypes.byref(free), ctypes.byref(to), None)
                out += self.room.raw[:len(self.room) - free.value]
                if r != 3:  # not "needs more output"
                    break
            if r == 1:
                return (TRAILING if left.value else ok(bytes(out))), bytes(out)
            if r == 2:
                return TRUNCATED, b''
            name = lib.BrotliDecoderErrorString(lib.BrotliDecoderGetErrorCode(s)).decode().replace('_ERROR_FORMAT_', '')
            return ('refused', 'BLOCK_LENGTH_2' if name == 'BLOCK_LENGTH_1' else name), b''
        finally:
            lib.BrotliDecoderDestroyInstance(s)

    def encode(self, raw, quality=11, window=22, mode=0):
        size = ctypes.c_size_t(self.lib.BrotliEncoderMaxCompressedSize(len(raw)) + 1024)
        out = ctypes.create_string_buffer(size.value)
        if not self.lib.BrotliEncoderCompress(quality, window, mode, len(raw), raw, ctypes.byref(size), out):
            sys.exit(f'the encoder failed at quality {quality}, window {window}')
        return out.raw[:size.value]


# Two faults for which RFC 7932 says "the stream should be rejected as invalid" and yeast has no check,
# so that google/brotli judges them alone: a simple prefix code that lists a symbol twice (section 3.4),
# and a distance of zero from one of the last four (section 4). A negative one yeast does refuse.
UNCHECKED = {('refused', 'SIMPLE_HUFFMAN_SAME'), ('refused', 'DISTANCE')}


class Yeast:
    """Mark Adler's decoder through ctypes."""

    def __init__(self, judge):
        self.lib = ctypes.CDLL(str(judge / 'libyeast.so'))
        self.lib.yeast.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int]
        self.free = ctypes.CDLL(None).free
        self.free.argtypes = [ctypes.c_void_p]

    def decode(self, data):
        dest, got, size = ctypes.c_void_p(), ctypes.c_size_t(), ctypes.c_size_t(len(data))
        r = self.lib.yeast(ctypes.byref(dest), ctypes.byref(got), data, ctypes.byref(size), 0)
        out = ctypes.string_at(dest, got.value) if dest.value else b''
        self.free(dest)
        if r == 0:
            return (TRAILING if size.value < len(data) else ok(out)), out
        return (TRUNCATED if r == 2 else ('refused', '')), b''


class Judges:
    """The verdict both give, and which faults have been expected."""

    def __init__(self, judge):
        self.google, self.yeast = Google(judge), Yeast(judge)
        self.seen, self.differ = collections.Counter(), collections.Counter()
        self.unseen, self.split = collections.Counter(), []  # what yeast took of UNCHECKED; other disagreements

    def verdict(self, name, data, raw=None):
        (g, a), (y, b) = self.google.decode(data), self.yeast.decode(data)
        if g in UNCHECKED and (y[0] == 'ok' or y == TRAILING):
            self.unseen[g[1]] += 1
        elif (g[0] == 'ok', g == TRAILING, a) != (y[0] == 'ok', y == TRAILING, b):
            self.split.append(f'{name}: google/brotli says {g}, yeast {y}: {data[:64].hex()}')
        if raw is not None and g != ok(raw):
            sys.exit(f'{name}: written to give {ok(raw)}, and the judges say {g}: {data[:64].hex()}')
        if g[0] != y[0]:
            self.differ[g, y[0]] += 1
        self.seen[g[-1] if g[0] == 'refused' else g[0]] += 1
        return g


# Writing streams ------------------------------------------------------------------------------

INSERT = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 1), (8, 1), (10, 2), (14, 2), (18, 3), (26, 3), (34, 4), (50, 4), (66, 5),
          (98, 5), (130, 6), (194, 7), (322, 8), (578, 9), (1090, 10), (2114, 12), (6210, 14), (22594, 24)]
COPY = [(2, 0), (3, 0), (4, 0), (5, 0), (6, 0), (7, 0), (8, 0), (9, 0), (10, 1), (12, 1), (14, 2), (18, 2), (22, 3), (30, 3), (38, 4),
        (54, 4), (70, 5), (102, 5), (134, 6), (198, 7), (326, 8), (582, 9), (1094, 10), (2118, 24)]
COUNT = [(1, 2), (5, 2), (9, 2), (13, 2), (17, 3), (25, 3), (33, 3), (41, 3), (49, 4), (65, 4), (81, 4), (97, 4), (113, 5), (145, 5),
         (177, 5), (209, 5), (241, 6), (305, 6), (369, 7), (497, 8), (753, 9), (1265, 10), (2289, 11), (4337, 12), (8433, 13), (16625, 24)]
CELLS = {(0, 0): 2, (0, 1): 3, (1, 0): 4, (1, 1): 5, (0, 2): 6, (2, 0): 7, (1, 2): 8, (2, 1): 9, (2, 2): 10}  # insert, copy codes by eights
LENGTH_ORDER = [1, 2, 3, 4, 0, 5, 17, 6, 16, 7, 8, 9, 10, 11, 12, 13, 14, 15]
LENGTH_BITS = {0: (0, 2), 4: (1, 2), 3: (2, 2), 2: (3, 3), 1: (7, 4), 5: (15, 4)}


def coded(table, n):
    """`n` as a code of `table`, its extra bits and their number."""
    c = max(i for i, (first, _) in enumerate(table) if first <= n)
    return c, n - table[c][0], table[c][1]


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

    def done(self):
        self.align()
        return bytes(self.out)


def shape(rng, n, deepest):
    """The lengths of a complete code of `n` symbols, none over `deepest`."""
    leaves, skew = [0], rng.random()
    while len(leaves) < n:
        open_ = [i for i, d in enumerate(leaves) if d < deepest] if len(leaves) < 64 or rng.random() < 0.02 or max(leaves) == deepest else range(len(leaves))
        i = max(open_, key=leaves.__getitem__) if rng.random() < skew and max(leaves) < deepest else rng.choice(open_)
        leaves[i] += 1
        leaves.append(leaves[i])
    rng.shuffle(leaves)
    return leaves


def codes(lens):
    """Each symbol's code, as the bits are sent, and its length (section 3.2)."""
    out, code, last = {}, 0, 0
    for n, s in sorted((n, s) for s, n in lens.items() if n):
        code <<= n - last
        out[s] = (int(format(code, f'0{n}b')[::-1], 2), n)
        code, last = code + 1, n
    return out


def runs(n, bits):
    """A run of `n`, 3 or more, as the extra bits of one repeat code after another."""
    return [n - 3] if n - 3 < 1 << bits else [*runs(((n - 3) >> bits) + 2, bits), (n - 3) & ((1 << bits) - 1)]


def simple_code(w, rng, order, alphabet):
    """The code of `order`, 1 to 4 symbols, described the short way (section 3.4)."""
    w.put(1, 2)
    w.put(len(order) - 1, 2)
    for s in order:
        w.put(s, (alphabet - 1).bit_length())
    if len(order) == 1:
        return {order[0]: (0, 0)}
    skew = len(order) == 4 and rng.random() < 0.5
    if len(order) == 4:
        w.put(skew, 1)
    return codes(dict(zip(order, [1, 2, 3, 3] if skew else {2: [1, 1], 3: [1, 2, 2], 4: [2] * 4}[len(order)], strict=True)))


def length_tokens(rng, seq):
    """The code lengths `seq` in section 3.5's alphabet: symbol, extra bits and their number."""
    tokens, i, prev, thrift = [], 0, 8, rng.random()
    while i < len(seq):
        n = next((j for j in range(i, len(seq)) if seq[j] != seq[i]), len(seq)) - i
        repeats = n >= 3 and seq[i] in {0, prev} and rng.random() < thrift
        if repeats:
            n = rng.randint(3, n) if rng.random() < 0.2 else n
            kind, bits = (17, 3) if seq[i] == 0 else (16, 2)
            tokens += [(kind, x, bits) for x in runs(n, bits)]
            i += n
        if not repeats or (i < len(seq) and seq[i] == seq[i - 1]):  # a second repeat code would add to the first
            tokens.append((seq[i], 0, 0))
            i += 1
        prev = seq[i - 1] or prev
    return tokens


def write_code(w, rng, used, alphabet):
    """A prefix code with the symbols `used` and perhaps more, described to `w`: its codes."""
    used = set(used) or {rng.randrange(alphabet)}
    if rng.random() < 0.3:
        used |= {rng.randrange(alphabet) for _ in range(rng.choice([1, 3, 40]))}
    order = sorted(used)
    rng.shuffle(order)
    if len(order) == 1 or (len(order) <= 4 and rng.random() < 0.7):
        return simple_code(w, rng, order, alphabet)
    lens = dict(zip(order, shape(rng, len(order), 15), strict=True))
    tokens = length_tokens(rng, [lens.get(s, 0) for s in range(max(lens) + 1)])
    kinds = sorted({t[0] for t in tokens})
    alone = len(kinds) == 1
    own = {kinds[0]: rng.randint(1, 5)} if alone else dict(zip(kinds, shape(rng, len(kinds), 5), strict=True))
    skip = rng.choice([k for k in (0, 2, 3) if not any(own.get(s) for s in LENGTH_ORDER[:k])])
    w.put(skip, 2)
    space = 32
    for s in LENGTH_ORDER[skip:]:
        w.put(*LENGTH_BITS[own.get(s, 0)])
        space -= 32 >> own[s] if own.get(s) else 0
        if space == 0:
            break
    how = {kinds[0]: (0, 0)} if alone else codes(own)
    for s, x, bits in tokens:
        w.put(*how[s])
        w.put(x, bits)
    return codes(lens)


def ferment(word, i):
    """`word` with the character at `i` made a capital, by section 8's rule, and where the next is."""
    c = word[i]
    if c < 192:
        if ord('a') <= c <= ord('z'):
            word[i] ^= 32
        return i + 1
    if c < 224:
        if i + 1 < len(word):
            word[i + 1] ^= 32
        return i + 2
    if i + 2 < len(word):
        word[i + 2] ^= 5
    return i + 3


class Writer:
    """A stream written command by command; what it must give is `out`."""

    def __init__(self, rng, words, window):
        self.rng, self.words, self.w, self.out = rng, words, Bits(), bytearray()
        self.ring, self.far = [4, 11, 15, 16], (1 << window) - 16
        if window == 16:
            self.w.put(0, 1)
        elif window > 17:
            self.w.put((window - 17) << 1 | 1, 4)
        else:
            self.w.put((0 if window == 17 else window - 8) << 4 | 1, 7)

    def word(self, n, which, transform):
        at = sum(k << tables.NDBITS[k] for k in range(4, n)) + which * n
        raw = bytearray(self.words[at:at + n])
        rule = tables.transforms()[16 * transform:16 * transform + 16]
        kind, before, after = chr(rule[6]), rule[1:1 + rule[0] - 48], rule[8:8 + rule[7] - 48]
        if kind in 'abcdefghi':
            raw = raw[ord(kind) - 96:]
        elif kind in 'rstuvwxyz':
            raw = raw[:max(0, n - (ord(kind) - 113))]
        elif kind != 'I':
            i = 0
            while i < n:
                i = ferment(raw, i)
                if kind == 'F':
                    break
        return before + bytes(raw) + after

    def reach(self):
        return min(len(self.out), self.far)

    # A compressed meta-block: `start`, commands, `finish`.

    def start(self, kinds=(1, 1, 1), codes_=(1, 1), postfix=0, direct=0):
        """`kinds` how many block types of each category, `codes_` how many literal and distance
        codes."""
        rng = self.rng
        self.kinds, self.postfix, self.direct = kinds, postfix, direct << postfix
        self.trees = codes_
        self.modes = [rng.randrange(4) for _ in range(kinds[0])]
        self.maps = [[rng.randrange(codes_[0]) if rng.random() < 0.7 else 0 for _ in range(64 * kinds[0])],
                     [rng.randrange(codes_[1]) for _ in range(4 * kinds[2])]]
        self.type, self.before = [0] * 3, [1] * 3
        self.first = [self.count() if k > 1 else None for k in kinds]
        self.left = [COUNT[f[0]][0] + f[1] if f else 1 << 24 for f in self.first]
        self.tokens, self.from_ = [], len(self.out)

    def count(self):
        c = self.rng.choice([0, 0, 1, 2, 5, 9, 25]) if self.rng.random() < 0.9 else self.rng.randrange(26)
        return c, self.rng.randrange(1 << COUNT[c][1]), COUNT[c][1]

    def tick(self, c):
        """One more element of category `c`, after a block switch when its block is used up."""
        if self.left[c] == 0:
            n, now = self.kinds[c], self.type[c]
            to = self.rng.randrange(n)
            ways = [to + 2] + [0] * (to == self.before[c]) + [1] * (to == (now + 1) % n)
            count = self.count()
            self.tokens += [(('type', c), self.rng.choice(ways), 0, 0), (('count', c), *count)]
            self.before[c], self.type[c], self.left[c] = now, to, COUNT[count[0]][0] + count[1]
        self.left[c] -= 1

    def command(self, text, copy=None, how=None):
        """`text`, and then a copy of `copy` bytes: `how` is a distance, 'last' for the last one
        again with no distance sent, ('ring', CODE) for one of the first 16 distance codes, or
        ('word', WHICH, TRANSFORM). With no `copy` the meta-block ends after `text`."""
        ends = copy is None
        ic, ix, ib = coded(INSERT, len(text))
        cc, cx, cb = coded(COPY, copy or self.rng.randint(2, 300))
        implicit = ic < 8 and cc < 16 and (how == 'last' or (ends and self.rng.random() < 0.5))
        cell = cc >> 3 if implicit else CELLS[ic >> 3, cc >> 3]
        self.tick(1)
        self.tokens.append((('command', self.type[1]), cell << 6 | (ic & 7) << 3 | cc & 7, ix | cx << ib, ib + cb))
        lut = tables.contexts()
        for b in text:
            self.tick(0)
            p1, p2 = (self.out[-1] if self.out else 0), (self.out[-2] if len(self.out) > 1 else 0)
            m = 512 * self.modes[self.type[0]]
            self.tokens.append((('literal', self.maps[0][64 * self.type[0] + (lut[m + p1] | lut[m + 256 + p2])]), b, 0, 0))
            self.out.append(b)
        if ends:
            return
        reach = self.reach()
        code, x, bits = 0, 0, 0
        if how == 'last':
            d = self.ring[0]
        elif isinstance(how, tuple) and how[0] == 'ring':
            code = how[1]
            d = self.near(code)
        else:
            d = reach + 1 + (how[1] | how[2] << tables.NDBITS[copy]) if isinstance(how, tuple) else how
            code, x, bits = self.distance(d)
        if not implicit:
            self.tick(2)
            self.tokens.append((('distance', self.maps[1][4 * self.type[2] + min(copy, 5) - 2]), code, x, bits))
        if d <= reach:
            for _ in range(copy):
                self.out.append(self.out[-d])
            if code:
                self.ring = [d, *self.ring[:3]]
        else:
            at = d - reach - 1
            self.out += self.word(copy, at & ((1 << tables.NDBITS[copy]) - 1), at >> tables.NDBITS[copy])

    def near(self, code):
        """The distance a code under 16 stands for (section 4)."""
        if code < 4:
            return self.ring[code]
        k = code - (4 if code < 10 else 10)
        return self.ring[code >= 10] + (1 if k & 1 else -1) * (k // 2 + 1)

    def distance(self, d):
        if d <= self.direct:
            return 15 + d, 0, 0
        v = d - self.direct - 1
        high = (v >> self.postfix) + 4
        bits = high.bit_length() - 2
        return (16 + self.direct + ((2 * (bits - 1) + (high >> bits & 1)) << self.postfix | v & ((1 << self.postfix) - 1)),
                high & ((1 << bits) - 1), bits)

    def length(self, n, last):
        """ISLAST, ISLASTEMPTY and MLEN."""
        self.w.put(1 if last else 0, 2 if last else 1)
        nibbles = max(4, ((n - 1).bit_length() + 3) // 4)
        self.w.put(nibbles - 4, 2)
        self.w.put(n - 1, 4 * nibbles)

    def small(self, n):
        """A number from 1 to 256 (9.2)."""
        if n == 1:
            self.w.put(0, 1)
        else:
            k = (n - 1).bit_length() - 1
            self.w.put(1 | k << 1, 4)
            self.w.put(n - 1 - (1 << k), k)

    def write_map(self, values, trees):
        w, rng = self.w, self.rng
        self.small(trees)
        if trees == 1:
            return
        moved = rng.random() < 0.5
        if moved:
            front, out = list(range(256)), []
            for v in values:
                k = front.index(v)
                out.append(k)
                front.insert(0, front.pop(k))
            values = out
        longest = rng.choice([0, 0, rng.randint(1, 16)])
        w.put(1 | (longest - 1) << 1 if longest else 0, 5 if longest else 1)
        tokens, i = [], 0
        while i < len(values):
            n = next((j for j in range(i, len(values)) if values[j]), len(values)) - i
            if longest and n >= 2:
                k = min(longest, n.bit_length() - 1)
                n = min(n, (2 << k) - 1)
                tokens.append((k, n - (1 << k), k))
                i += n
            else:
                tokens.append((values[i] + longest if values[i] else 0, 0, 0))
                i += 1
        how = write_code(w, rng, {t[0] for t in tokens}, trees + longest)
        for s, x, bits in tokens:
            w.put(*how[s])
            w.put(x, bits)
        w.put(moved, 1)

    def finish(self, last=False):
        w, rng, used, how = self.w, self.rng, collections.defaultdict(set), {}
        for key, s, _, _ in self.tokens:
            used[key].add(s)
        self.length(len(self.out) - self.from_, last)
        if not last:
            w.put(0, 1)
        for c in range(3):
            self.small(self.kinds[c])
            if self.first[c]:
                how['type', c] = write_code(w, rng, used['type', c], self.kinds[c] + 2)
                how['count', c] = write_code(w, rng, used['count', c] | {self.first[c][0]}, 26)
                w.put(*how['count', c][self.first[c][0]])
                w.put(*self.first[c][1:])
        w.put(self.postfix | (self.direct >> self.postfix) << 2, 6)
        for m in self.modes:
            w.put(m, 2)
        self.write_map(self.maps[0], self.trees[0])
        self.write_map(self.maps[1], self.trees[1])
        for name, n, alphabet in (('literal', self.trees[0], 256), ('command', self.kinds[1], 704),
                                  ('distance', self.trees[1], 16 + self.direct + (48 << self.postfix))):
            for i in range(n):
                how[name, i] = write_code(w, rng, used[name, i], alphabet)
        for key, s, x, bits in self.tokens:
            w.put(*how[key][s])
            w.put(x, bits)

    # The other meta-blocks, and the end.

    def stored(self, data):
        self.length(len(data), last=False)
        self.w.put(1, 1)
        self.w.align()
        self.w.out += data
        self.out += data

    def metadata(self, data, last=False):
        n = (len(data) - 1).bit_length() if data else 0
        size = 0 if not data else max(1, (n + 7) // 8)
        self.w.put(1 if last else 0, 2 if last else 1)
        self.w.put(3, 3)
        self.w.put(size, 2)
        self.w.put(len(data) - 1 if data else 0, 8 * size)
        self.w.align()
        self.w.out += data

    def end(self):
        self.w.put(3, 2)
        return self.w.done()


def some(rng):
    """1 mostly; else up to 6, or anything up to 256."""
    r = rng.random()
    return 1 if r < 0.4 else rng.randint(2, 6) if r < 0.95 else rng.randint(7, 256)


def random_block(s, rng, text, size, last):
    kinds = (some(rng), some(rng), some(rng))
    s.start(kinds, (min(some(rng), 64 * kinds[0]), min(some(rng), 4 * kinds[2])), rng.randrange(4), rng.choice([0, 0, 1, rng.randrange(16)]))
    top = 1 << rng.randint(1, 8)
    stop = len(s.out) + size
    while True:
        n = rng.choice([0, 0, 1, 2, 3, rng.randrange(10), rng.randrange(80), rng.randrange(400)])
        at = rng.randrange(len(text) - n)
        lit = text[at:at + n] if rng.random() < 0.7 else bytes(rng.randrange(top) for _ in range(n))
        if n and len(s.out) + n >= stop and rng.random() < 0.5:
            s.command(lit)
            break
        copy = rng.randint(2, 9) if rng.random() < 0.6 else rng.randint(2, 60) if rng.random() < 0.9 else rng.randint(2, 3000)
        reach, r = min(len(s.out) + n, s.far), rng.random()
        near = [c for c in range(16) if 1 <= s.near(c) <= reach]
        if (r < 0.3 or reach == 0):
            copy = rng.randint(4, 24)
            how = ('word', rng.randrange(1 << tables.NDBITS[copy]), rng.randrange(121))
        elif r < 0.45 and 1 <= s.ring[0] <= reach:
            how = 'last'
        elif r < 0.65 and near:
            how = ('ring', rng.choice(near))
        else:
            how = rng.randint(1, min(reach, 1 << rng.randint(0, 24)))
        read = len(s.out) + n
        s.command(lit, copy, how)
        # A word that a transform leaves empty cannot be last: its distance would never be read.
        if len(s.out) >= stop and len(s.out) > read:
            break
    s.finish(last)


def random_stream(seed, words, text):
    rng = random.Random(seed)
    s = Writer(rng, words, rng.randint(10, 24))
    count = rng.randint(1, 5)
    for i in range(count):
        r, last = rng.random(), i + 1 == count
        if r < 0.1:
            s.stored(rng.randbytes(rng.choice([1, 9, 700])))
        elif r < 0.2:
            s.metadata(rng.randbytes(rng.choice([0, 1, 256, 257, 70000])), last)
            if last:
                return s.w.done(), bytes(s.out)
        else:
            random_block(s, rng, text, rng.choice([1, 20, 300, 3000]), last)
            if last:
                return s.w.done(), bytes(s.out)
    return s.end(), bytes(s.out)


# The sections ---------------------------------------------------------------------------------

def held_tables(cli):
    got = subprocess.run([cli, 'tables'], capture_output=True, text=True, check=True).stdout.split()  # noqa: S603 -- our own program
    want = [str(x) for x in (0x5136cb04, zlib.crc32(tables.transforms()), zlib.crc32(tables.contexts()))]
    if got != want:
        sys.exit(f'tables: the program holds {got}, the RFC gives {want}')
    print("tables: the dictionary, transforms and contexts are the RFC's")


def shipped(run, j, judge, google, adler):
    """c1: small streams, for the sections that break them."""
    small, data = {}, google / 'tests' / 'testdata'
    theirs, good, bad = data.glob('*.compressed*'), adler.glob('good/*.gen'), adler.glob('bad/*')
    theirs, good, bad = sorted(theirs), sorted(good), sorted(bad)
    if [len(theirs), len(good), len(bad)] != SHIPPED:
        sys.exit(f'{len(theirs)}, {len(good)} and {len(bad)} test files where the pins have {SHIPPED}')
    for p in theirs:
        raw, packed = (data / p.name.split('.compressed')[0]).read_bytes(), p.read_bytes()
        run.add('c1-shipped', p.name, 'plain', packed, j.verdict(p.name, packed, raw))
        if len(packed) < 200 and len(raw) < 100000:
            small[p.name] = packed
    for p in [*good, *bad]:
        name = f'{p.parent.name}/{p.name}'
        packed = p.read_bytes() if p.suffix != '.gen' else subprocess.run([judge / 'brogen'], input=p.read_bytes(), capture_output=True, check=True).stdout  # noqa: S603
        want = j.verdict(name, packed)
        if (want[0] == 'ok') != (p.parent.name == 'good'):
            sys.exit(f'{name}: the judges say {want}')
        run.add('c1-shipped', name, 'plain', packed, want)
        small[name] = packed
    routes = Path('conformance/routes')
    for c in json.loads((routes / 'cases.json').read_text())['cases']:
        if c['export'] != 'brotli_decompress' or c.get('error') == 3:  # past the caller's limit: c8
            continue
        given = c['args'][0]
        packed = bytes.fromhex(given['hex']) if 'hex' in given else (routes / given['file']).read_bytes()
        want, raw = j.verdict(c['name'], packed), j.google.decode(packed)[1]
        code = {'ok': None, 'truncated': 2}.get(want[0], 1)
        if code != c.get('error') or (code is None and hashlib.sha256(raw).hexdigest() != c['output_sha256']):
            sys.exit(f"{c['name']}: the judges say {want}")
        run.add('c1-shipped', c['name'], 'plain', packed, want)
    return small


def encoded(run, j, corpus):
    """c2."""
    rng = random.Random(2)
    raws = {'nothing': b'', 'a byte': b'a', 'noise': rng.randbytes(100000), 'a run': b'\0' * 1000000, 'two bytes': b'ab' * 40000}
    for p in sorted(corpus.iterdir()):
        raws[p.name] = p.read_bytes()[300000:500000]
    for name, raw in raws.items():
        for quality in range(12):
            window = rng.randint(10, 24)
            mode = rng.randrange(3)
            title = f'{name}, quality {quality}, window {window}, mode {mode}'
            packed = j.google.encode(raw, quality, window, mode)
            run.add('c2-encoded', title, 'plain', packed, j.verdict(title, packed, raw))
    for p in sorted(corpus.iterdir()):
        packed = j.google.encode(p.read_bytes(), 5, 24)
        run.add('c2-encoded', f'{p.name}, whole', 'plain', packed, j.verdict(p.name, packed, p.read_bytes()))


def written(run, j, words, text):
    """c3: some of the streams, for c6."""
    kept = []
    for seed in range(1500):
        packed, raw = random_stream(seed, words, text)
        run.add('c3-written', f'seed {seed}', 'plain', packed, j.verdict(f'seed {seed}', packed, raw))
        if len(packed) < 3000:
            kept.append(packed)
    return kept


def every_word(run, j, words):
    """c4."""
    rng = random.Random(4)
    for n in range(4, 25):
        s = Writer(rng, words, 24)
        s.start()
        for which in range(1 << tables.NDBITS[n]):
            s.command(b'', n, ('word', which, 0))
        s.finish(last=True)
        t = Writer(rng, words, 18)
        t.start()
        for transform in range(121):
            for _ in range(12):
                t.command(b'x', n, ('word', rng.randrange(1 << tables.NDBITS[n]), transform))
        t.finish(last=True)
        for name, w in ((f'every word of {n}', s), (f'every transform of words of {n}', t)):
            packed = w.w.done()
            run.add('c4-words', name, 'plain', packed, j.verdict(name, packed, bytes(w.out)))


def damaged(run, j, small, kept):
    """c5 and c6."""
    rng = random.Random(5)
    for name, data in {**small, **{f'written {i}': d for i, d in enumerate(sorted(kept, key=len)[:40])}}.items():
        for n in range(len(data)):
            run.add('c5-truncated', f'{name}, {n} bytes', 'plain', data[:n], j.verdict(f'{name}, its first {n} bytes', data[:n]))
        for i in range(len(data)):
            for x in (1, 128, rng.randint(1, 255)):
                bad = bytearray(data)
                bad[i] ^= x
                title = f'{name}, byte {i} by {x}'
                run.add('c6-changed', title, 'plain', bytes(bad), j.verdict(title, bytes(bad)))
    for i, data in enumerate(kept * 6):
        bad = bytearray(data)
        for _ in range(rng.choice([1, 1, 2, 5])):
            bit = rng.randrange(min(8 * len(bad), rng.choice([60, 400, 1 << 30])))
            bad[bit >> 3] ^= 1 << (bit & 7)
        run.add('c6-changed', f'written {i}, bits flipped', 'plain', bytes(bad), j.verdict(f'written {i}, bits flipped', bytes(bad)))


def trailing(run, j, small, corpus):
    """c7."""
    text = (corpus / 'xml').read_bytes()[:5000]
    for name, data in {**small, 'text': j.google.encode(text), 'stored': j.google.encode(random.Random(7).randbytes(500), 0)}.items():
        for tail in (b'\0', b'x', bytes(20), data):
            run.add('c7-trailing', f'{name}, then {len(tail)} bytes', 'plain', data + tail, j.verdict(name, data + tail))


def limit(run, j, words, text):
    """c8."""
    for n, want in ((0, None), (65535, None), (65536, None), (65537, LIMIT), (1 << 26, LIMIT)):
        for name, raw in (('zeros', bytes(n)), ('text', (text * (n // len(text) + 1))[:n])):
            for quality in (0, 5):
                packed = j.google.encode(raw, quality)
                run.add('c8-limit', f'{n} bytes of {name}, quality {quality}', 'cap', packed, want or j.verdict(name, packed, raw))
    for n in range(41):
        for name, raw in (('zeros', bytes(n)), ('text', text[:n])):
            for quality in (0, 11):
                packed = j.google.encode(raw, quality)
                run.add('c8-limit', f'{n} bytes of {name}, quality {quality}, cap 7', 'cap7', packed, LIMIT if n > 7 else j.verdict(name, packed, raw))
    for seed in range(300):
        packed, raw = random_stream(10000 + seed, words, text)
        run.add('c8-limit', f'seed {10000 + seed}', 'cap', packed, ok(raw) if len(raw) <= 65536 else LIMIT)


def main():
    cli, judge, google, adler, corpus, work = sys.argv[1:7]
    result = sys.argv[sys.argv.index('--result') + 1] if '--result' in sys.argv else None
    judge, google, corpus = Path(judge), Path(google), Path(corpus)
    held_tables(cli)
    j = Judges(judge)
    run = Run(cli, work)
    words = (google / 'c' / 'common' / 'dictionary.bin').read_bytes()
    text = (corpus / 'dickens').read_bytes()[:200000]
    small = shipped(run, j, judge, google, Path(adler))
    encoded(run, j, corpus)
    kept = written(run, j, words, text)
    every_word(run, j, words)
    damaged(run, j, small, kept)
    trailing(run, j, small, corpus)
    limit(run, j, words, text)
    print('expected:', dict(j.seen.most_common()))
    print('where yeast gives another reason to refuse:', {f'{g[-1]} / {y}': n for (g, y), n in j.differ.items()})
    print('streams yeast took that google/brotli and the RFC refuse:', dict(j.unseen))
    if j.split:
        sys.exit(f'the judges disagree on {len(j.split)} streams:\n' + '\n'.join(j.split[:40]))
    missing = [n for n in NAMES if not j.seen[n]]
    if missing:
        sys.exit(f'no stream was refused as {", ".join(missing)}')
    run.finish("google/brotli 1.2.1 and Mark Adler's yeast, which share no code; the port follows RFC 7932", result)


if __name__ == '__main__':
    main()
