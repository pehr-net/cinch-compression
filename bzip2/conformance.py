"""The conformance run of bzip2/decompress, judged by libbzip2.

    python3 -I bzip2/conformance.py CLI JUDGE SOURCE CORPUS WORK [--result PATH]

CLI is bzip2/cli.cinch built; JUDGE a directory with libbz2.so and bzip2(1), both built from
bzip2 at its pin (upstream.json, steps/bzip2-conformance.sh); SOURCE that checkout, whose sample
files and randtable.c are read in place; CORPUS the Silesia files directory; WORK a directory
this run fills with the files it hands CLI (a cache: tagged, replaced on every run). Runs on the
VM, in the build sandbox, through the porting kit's `bzip2-conformance` step.

Every case is a file, the mode CLI reads it in, and the verdict expected of it: `ok` with the
output's length and CRC-32, `refused` with libbzip2's name for the fault, `truncated`, or
`limit`. The expected verdict is libbzip2's, stream by stream as bzip2(1) reads a file (`verdict`),
except where the file is made from known bytes, which it must give back. b6 also asks bzip2(1)
itself.

  b1. shipped: bzip2's own sample files, and our randomising table against randtable.c.
  b2. levels: corpus slices, random bytes, runs and empty input at levels 1 to 9.
  b3. written: streams this file writes, which bzip2 1.0.8 reads and does not write: randomised
      blocks, codes of 1 to 20 bits, sets of lengths with codes missing and too many, 2 to 6
      tables, more selectors than a block can use, and run lengths at each edge.
  b4. truncated: every prefix of small files.
  b5. changed: each byte of small files changed in turn, three ways.
  b6. streams: several streams, empty ones, bytes after the last, and short or wrong headers.
  b7. broken: streams this file writes with one field wrong and the checksums right, whole and
      cut at every byte: where a fault becomes one, and not a file cut short, is part of the
      verdict.
  b8. limit: 65536 and 65537 bytes of output, and 64 MiB, read with the 65536-byte cap.
  b9. large: every Silesia file whole at level 9, and xml at level 1.
  b10. many: streams of up to 100,000 blocks, and files of as many streams, read with a stack of
      2 MiB, which a step that kept a frame would run out of.
"""

import ctypes
import random
import re
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'steps'))
from cases import Run, ok

CAP = 65536
MAGIC, DATA = ('refused', 'DATA_ERROR_MAGIC'), ('refused', 'DATA_ERROR')
RUNA, RUNB = 0, 1


class Stream(ctypes.Structure):
    """bz_stream (bzlib.h)."""

    _fields_ = [('next_in', ctypes.c_void_p), ('avail_in', ctypes.c_uint), ('in_lo', ctypes.c_uint), ('in_hi', ctypes.c_uint),
                ('next_out', ctypes.c_void_p), ('avail_out', ctypes.c_uint), ('out_lo', ctypes.c_uint), ('out_hi', ctypes.c_uint),
                ('state', ctypes.c_void_p), ('alloc', ctypes.c_void_p), ('free', ctypes.c_void_p), ('opaque', ctypes.c_void_p)]


class Bzip2:
    """libbzip2 through ctypes: its verdict on a file, and its compressor."""

    ROOM = 1 << 20

    def __init__(self, judge):
        self.lib = ctypes.CDLL(str(judge / 'libbz2.so'))
        self.lib.BZ2_bzlibVersion.restype = ctypes.c_char_p
        self.lib.BZ2_bzBuffToBuffCompress.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint), ctypes.c_char_p, ctypes.c_uint, *[ctypes.c_int] * 3]
        self.program = judge / 'bzip2'

    def compress(self, raw, level=9):
        size = ctypes.c_uint(len(raw) + len(raw) // 50 + 1000)
        out = ctypes.create_string_buffer(size.value)
        r = self.lib.BZ2_bzBuffToBuffCompress(out, ctypes.byref(size), raw, len(raw), level, 0, 0)
        if r != 0:
            sys.exit(f'libbzip2 does not compress: {r}')
        return ctypes.string_at(out, size.value)

    def stream(self, data):
        """One stream at the start of `data`: how it ended, its output, and the bytes read."""
        s = Stream()
        held = ctypes.create_string_buffer(data, len(data) + 1)
        room = ctypes.create_string_buffer(self.ROOM)
        self.lib.BZ2_bzDecompressInit(ctypes.byref(s), 0, 0)
        s.next_in, s.avail_in = ctypes.addressof(held), len(data)
        out = []
        while True:
            s.next_out, s.avail_out = ctypes.addressof(room), self.ROOM
            r = self.lib.BZ2_bzDecompress(ctypes.byref(s))
            out.append(ctypes.string_at(room, self.ROOM - s.avail_out))
            if r == 0 and s.avail_out == 0:
                continue
            how = {0: 'truncated', 4: 'end', -4: 'DATA_ERROR', -5: 'DATA_ERROR_MAGIC'}[r]
            break
        self.lib.BZ2_bzDecompressEnd(ctypes.byref(s))
        return how, b''.join(out), len(data) - s.avail_in

    def verdict(self, data):
        """The file as bzip2.c's uncompressStream reads it."""
        out, at = [], 0
        while True:
            how, raw, n = self.stream(data[at:])
            if how == 'DATA_ERROR_MAGIC' and at:
                return ok(b''.join(out))
            if how == 'truncated':
                return ('truncated',)
            if how != 'end':
                return ('refused', how)
            out.append(raw)
            at += n
            if at == len(data):
                return ok(b''.join(out))

    def accepts(self, data):
        """Whether bzip2(1) reads the file, and what it writes."""
        r = subprocess.run([str(self.program), '-dc'], input=data, capture_output=True, check=False)  # noqa: S603 -- built from the pin
        return ok(r.stdout) if r.returncode == 0 else None


# Writing streams -------------------------------------------------------------------------

def crc(raw):
    c = 0xffffffff
    for b in raw:
        c ^= b << 24
        for _ in range(8):
            c = (c << 1 ^ 0x04c11db7) & 0xffffffff if c >> 31 else c << 1
    return c ^ 0xffffffff


def unrun(block):
    """The first run-length step undone."""
    out, i, equal = bytearray(), 0, 0
    while i < len(block):
        if equal == 4:
            out += out[-1:] * block[i]
            equal = 0
        else:
            equal = equal + 1 if equal and block[i] == out[-1] else 1
            out.append(block[i])
        i += 1
    return bytes(out)


def transform(block):
    """The last column of the sorted rotations, and the row of the block itself."""
    n = len(block)
    twice = block + block
    rows = sorted(range(n), key=lambda i: twice[i:i + n])
    return bytes(twice[i + n - 1] for i in rows), rows.index(0)


def digits(n):
    """A run of `n` as RUNA and RUNB."""
    out = []
    while n:
        out.append(RUNB if n % 2 == 0 else RUNA)
        n = (n - 1) // 2
    return out


def symbols(last, used):
    order, out, run = list(used), [], 0
    for b in last:
        k = order.index(b)
        if k == 0:
            run += 1
            continue
        out += [*digits(run), k + 1]
        run = 0
        order.insert(0, order.pop(k))
    return out + digits(run) + [len(used) + 1]


def codes(lens):
    out, code = {}, 0
    for size in range(1, 21):
        for s, n in enumerate(lens):
            if n == size:
                out[s] = (code, size)
                code += 1
        code <<= 1
    return out


def flat(alpha):
    return [max(1, (alpha - 1).bit_length())] * alpha


class Bits:
    def __init__(self):
        self.parts = []

    def put(self, value, n):
        self.parts.append(f'{value:0{n}b}')

    def bytes(self):
        s = ''.join(self.parts)
        s += '0' * (-len(s) % 8)
        return int('1' + s, 2).to_bytes(len(s) // 8 + 1, 'big')[1:]


def written(block, level=9, flips=None, **f):
    """A stream of one block, `block` its bytes after the first run-length step. `flips` are the
    places randomising changes. Fields given by name replace the right ones: `used` (byte
    values), `last` and `origin`, `syms`, `lens` (a list a table), `choose` (the table of each
    50 symbols), `extra` (selectors past those needed), `nsels`, `groups`, `raw`, `crc`, `total`,
    and `ones`, a count of 1 bits to write in place of the symbols."""
    raw = f.get('raw', unrun(block))
    if flips:
        block = bytes(b ^ (i in flips) for i, b in enumerate(block))
    last, origin = (f['last'], 0) if 'last' in f else transform(block)
    used = sorted(set(f.get('used', ())) | set(last))
    syms = f.get('syms') or symbols(last, used)
    alpha = len(used) + 2
    lens = f.get('lens') or [flat(alpha)] * 2
    count = (len(syms) + 49) // 50
    choose = f.get('choose') or [i % len(lens) for i in range(count)]
    choose = choose + [0] * f.get('extra', 0)
    w = Bits()
    w.put(int.from_bytes(b'BZh%d' % level, 'big'), 32)
    w.put(0x314159265359, 48)
    check = f.get('crc', crc(raw))
    w.put(check, 32)
    w.put(1 if flips else 0, 1)
    w.put(f.get('origin', origin), 24)
    rows = [sum(1 << 15 - (v & 15) for v in used if v >> 4 == k) for k in range(16)]
    w.put(sum(1 << 15 - k for k in range(16) if rows[k]), 16)
    for r in rows:
        if r:
            w.put(r, 16)
    w.put(f.get('groups', len(lens)), 3)
    w.put(f.get('nsels', len(choose)), 15)
    order = list(range(6))
    for c in choose:
        k = order.index(c)
        w.put((1 << k + 1) - 2, k + 1)
        order.insert(0, order.pop(k))
    for table in lens:
        now = table[0]
        w.put(now, 5)
        for n in table:
            while now != n:
                w.put(2 if now < n else 3, 2)
                now += 1 if now < n else -1
            w.put(0, 1)
    made = [codes(table) for table in lens]
    if 'ones' in f:
        w.put((1 << f['ones']) - 1, f['ones'])
        syms = []
    for i, s in enumerate(syms):
        w.put(*made[choose[min(i // 50, len(choose) - 1)]][s])
    w.put(0x177245385090, 48)
    w.put(f.get('total', check), 32)
    return w.bytes()


def flip_places(rnums, n):
    """The places randomising changes in a block of `n` bytes (BZ_RAND_UPD_MASK)."""
    out, togo, at = set(), 0, 0
    for i in range(n):
        if togo == 0:
            togo, at = rnums[at], (at + 1) % 512
        togo -= 1
        if togo == 1:
            out.add(i)
    return out


# The sections --------------------------------------------------------------------------------

def shipped(run, source):
    """b1."""
    for k in (1, 2, 3):
        run.add('b1-shipped', f'sample{k}', 'plain', (source / f'sample{k}.bz2').read_bytes(), ok((source / f'sample{k}.ref').read_bytes()))
    text = (source / 'randtable.c').read_text()
    table = text[text.index('BZ2_rNums[512]') + len('BZ2_rNums[512]'):]
    rnums = [int(n) for n in re.findall(r'\d+', table[:table.index('}')])]
    got = subprocess.run([run.cli, 'rnums'], capture_output=True, text=True, check=True).stdout.split()  # noqa: S603 -- our own program
    if len(rnums) != 512 or got != [str(n) for n in rnums]:
        sys.exit('bzip2/randtable.cinch is not randtable.c at the pin')
    return rnums


def levels(run, z, corpus):
    """b2."""
    rng = random.Random(1008)
    text = (corpus / 'dickens').read_bytes()[:1200000]
    samples = {'empty': b'', 'one': b'a', 'random': rng.randbytes(250000), 'zeros': bytes(3000000), 'short': text[:100],
               'pairs': b'ab' * 200000, 'text': text, 'every byte': bytes(range(256)) * 20,
               'mixed': text[:40000] + rng.randbytes(40000) + bytes(5000) + b'abc' * 9000 + rng.randbytes(300)}
    for name in ('xml', 'x-ray', 'ooffice', 'sao'):
        samples[name] = (corpus / name).read_bytes()[:400000]
    for n in (*range(1, 12), 254, 255, 256, 258, 259, 260, 263, 264, 518, 519, 520):
        samples[f'run of {n}'] = b'x' * n
        samples[f'run of {n} inside'] = b'ab' + b'x' * n + b'xyx'
    for name, raw in samples.items():
        for level in range(1, 10) if len(raw) > 1000 else (1, 9):
            run.add('b2-levels', f'{name} level {level}', 'plain', z.compress(raw, level), ok(raw))


def good(run, z, name, block, **f):
    """A stream that must give back its bytes; the judge must agree, or this file is wrong."""
    data = written(block, **f)
    want = ok(f.get('raw', unrun(block)))
    if z.verdict(data) != want:
        sys.exit(f'{name}: libbzip2 says {z.verdict(data)}, not {want}')
    run.add('b3-written', name, 'plain', data, want)


def randomised(run, z, rnums, text):
    """b3: randomised blocks."""
    rng = random.Random(1009)
    for n in (1, 2, 616, 617, 618, 619, 1336, 1337, 1338, 3000, 20000):
        block = text[5000:5000 + n]
        good(run, z, f'randomised, {n} bytes', block, flips=flip_places(rnums, n) or {n})
    # A run's length byte is itself changed: 612 bytes, then the run around place 617.
    for lead in range(611, 619):
        block = (b'pq' * 400)[:lead] + b'zzzz\x07' + b'end'
        good(run, z, f'randomised, a run after {lead} bytes', block, flips=flip_places(rnums, len(block)))
    # All 512 distances, and round again: a block of one value makes a cheap transform.
    n = 300000
    block = bytes(rng.choices(b'ab', k=n))
    good(run, z, 'randomised past the table', block, **long_block(block, flip_places(rnums, n)))


def odd_codes(run, z, text):
    """b3: Huffman codes."""
    rng = random.Random(1013)
    block = text[9000:12000]
    used = sorted(set(block))
    alpha = len(used) + 2
    for groups in range(2, 7):
        tables = []
        for _ in range(groups):
            order = rng.sample(range(alpha), alpha)
            lens = [0] * alpha
            left = 1 << 20
            for k, s in enumerate(order):
                rest = alpha - k - 1
                fits = [m for m in range(1, 21) if (1 << 20 - m) + rest <= left]
                lens[s] = rng.choice(fits[:6])
                left -= 1 << 20 - lens[s]
            tables.append(lens)
        good(run, z, f'{groups} tables of random lengths, codes missing', block, lens=tables)
        good(run, z, f'{groups} tables, the last alone used', block, lens=tables, choose=[groups - 1] * 80, nsels=80)
    for size in range(7, 21):
        good(run, z, f'every code of {size} bits', block, lens=[[size] * alpha] * 2)
    # Too many codes: the block's own symbols fill the code, and unused ones come after.
    small = b'abacabad' * 40
    values = b'abcdefghijklmnop'
    syms = symbols(transform(small)[0], sorted(set(values)))
    used_syms = sorted(set(syms))
    size = (len(used_syms) - 1).bit_length()
    for spare in (size, size + 1, 11, 20):
        lens = [size if s in used_syms else spare for s in range(len(values) + 2)]
        first = [s for s in range(len(lens)) if lens[s] == size]
        if all(codes(lens)[s][0] < 1 << size for s in used_syms) and len(first) >= len(used_syms):
            good(run, z, f'too many codes, spare ones of {spare} bits', small, used=values, lens=[lens] * 2)


def edges(run, z):
    """b3: selectors and run lengths."""
    good(run, z, '18002 selectors and 40 more', b'hello', extra=18041)
    good(run, z, '32767 selectors', b'hello', extra=32766)
    for count in (0, 1, 2, 250, 251, 252, 254, 255):
        good(run, z, f'a run length of {count}', b'aaaa' + bytes([count]))
        good(run, z, f'a run length of {count}, the byte again', b'aaaa' + bytes([count]) + b'aaaa' + bytes([count]) + b'a')
        good(run, z, f'a run length of {count}, another byte', b'baaaa' + bytes([count]) + b'c')
    good(run, z, 'a run length equal to its byte', b'\x04' * 5 + b'\x04' * 5)
    good(run, z, 'three equal at the end', b'abccc')
    for level in (1, 2, 9):
        n = level * 100000
        good(run, z, f'a full block at level {level}', b'\x00' * 10, level=level, last=bytes(n), raw=bytes(4 * n // 5))


def long_block(block, flips):
    """`written`'s fields for a randomised block too long for `transform`: its rows sorted by prefix
    doubling."""
    n = len(block)
    changed = bytes(b ^ (i in flips) for i, b in enumerate(block))
    rank, k = list(changed), 1
    while True:
        key = [rank[i] << 20 | rank[(i + k) % n] for i in range(n)]
        rows = sorted(range(n), key=key.__getitem__)
        rank, r = [0] * n, 0
        for a, b in pairwise(rows):
            r += key[a] != key[b]
            rank[b] = r
        if r == n - 1 or k >= n:
            break
        k *= 2
    return {'last': bytes(changed[i - 1] for i in rows), 'origin': rows.index(0), 'flips': {n}}


def small_files(z, corpus, rnums):
    """Small files for b4 and b5."""
    text, prose = (corpus / 'xml').read_bytes(), (corpus / 'dickens').read_bytes()
    rng = random.Random(1010)
    raws = {'prose 300': prose[3000:3300], 'xml 2k': text[:2000], 'random 100': rng.randbytes(100), 'runs': bytes(1000) + b'ab' * 300 + b'x' * 77}
    files = [(name, z.compress(raw, 1)) for name, raw in raws.items()]
    block = prose[7000:7700]
    files.append(('randomised', written(block, flips=flip_places(rnums, len(block)))))
    files.append(('two streams', z.compress(b'first') + z.compress(b'second', 1)))
    return files


def damaged(run, z, files):
    """b4 and b5."""
    rng = random.Random(1011)
    for name, data in files:
        for k in range(len(data)):
            run.add('b4-truncated', f'{name} cut at {k}', 'plain', data[:k], z.verdict(data[:k]))
        for p in range(len(data)):
            for flip in (1 << rng.randrange(8), 255, rng.randrange(1, 256)):
                b = bytearray(data)
                b[p] ^= flip
                b = bytes(b)
                run.add('b5-changed', f'{name} byte {p} flipped by {flip}', 'plain', b, z.verdict(b))


def several(run, z, corpus):
    """b6."""
    text = (corpus / 'xml').read_bytes()
    a, b, none = z.compress(text[:5000], 1), z.compress(text[5000:300000]), z.compress(b'')
    cases = {'two streams': a + b, 'level 9 then 1': b + a, 'an empty stream between': a + none + b, 'only empty streams': none * 3,
             'a hundred streams': z.compress(b'x', 1) * 100, 'nothing': b'', 'not bzip2': b'this is not a bzip2 file',
             'level 0': b'BZh0' + a[4:], 'level : (past 9)': b'BZh:' + a[4:], 'BZ0, the first bzip': b'BZ0' + a[3:]}
    for tail in (b'x', b'B', b'BZ', b'BZh', b'BZh9', b'BZx', b'BZh0', b'BZhx more', b'Bx', b'\0', bytes(20), b'junk, not a stream', a[:20], a[:-1]):
        cases[f'then {tail[:12]!r} ({len(tail)} bytes)'] = a + tail
    broken = bytearray(a)
    broken[-1] ^= 1
    cases['a broken stream after a good one'] = b + bytes(broken)
    cases['a good stream after a broken one'] = bytes(broken) + b
    for head in (b'B', b'BZ', b'BZh', b'BZh9', b'BZh91', b'BZh91AY&SY'):
        cases[f'{head!r} alone'] = head
    for name, data in cases.items():
        want = z.verdict(data)
        if data and (z.accepts(data) or want) != want:
            sys.exit(f'{name}: bzip2(1) says {z.accepts(data)}, the judge here {want}')
        if (z.accepts(data) is None) != (want[0] != 'ok'):
            sys.exit(f'{name}: bzip2(1) and the judge here differ on {want}')
        run.add('b6-streams', name, 'plain', data, want)


def broken(run, z):
    """b7."""
    block = b'the quick brown fox jumps over the lazy dog ' * 4
    alpha = len(set(block)) + 2
    n = len(block)
    whole = symbols(transform(block)[0], sorted(set(block)))
    long_run = [RUNA] * 21
    cases = {
        'origin at the end': written(block, origin=n), 'origin far past': written(block, origin=900011),
        'origin past the check in the header': written(block, origin=900010), 'an empty block': written(b'a', syms=[2], raw=b''),
        'one table': written(block, lens=[flat(alpha)]), 'groups 0': written(block, groups=0), 'groups 7': written(block, groups=7),
        'no selectors': written(block, nsels=0), 'too few selectors': written(block, choose=[0]),
        'a selector past the tables': written(block, choose=[2] * 20, lens=[flat(alpha)] * 3, groups=2),
        'a wrong block checksum': written(block, crc=1), 'a wrong stream checksum': written(block, total=1),
        'four equal bytes at the end': written(b'abcaaaa'), 'four equal bytes alone': written(b'aaaa'),
        'a block past its level': written(b'', level=1, last=bytes(100001), raw=bytes(80001)),
        'a block one byte short of a run length': written(b'', level=1, last=bytes(99999), raw=bytes(80000)),
        'a run of 21 digits': written(b'a', syms=[*long_run, 2], raw=b''), 'a run of 22 digits': written(b'a', syms=[*long_run, RUNA, 2], raw=b''),
        'a byte after a full block': written(b'ab', level=1, syms=[*digits(100000), 2, 3], raw=b''),
        'the end mark twice': written(block, syms=[*whole, alpha - 1])}
    # Codes of 8 bits, so a cut falls between any two symbols: the 22nd digit is itself the fault.
    cases['a run of 22 digits, a byte each'] = written(b'a', syms=[*long_run, RUNA, 2], raw=b'', lens=[[8] * 3] * 2)
    cases['a run of 21 digits, a byte each'] = written(b'a', syms=[*long_run, 2], raw=b'', lens=[[8] * 3] * 2)
    cases['a byte after a full block, a byte each'] = written(b'ab', level=1, syms=[*digits(100000), 2, 3], raw=b'', lens=[[8] * 4] * 2)
    for size in (1, 2, 3):
        cases[f'codes of {size} bits, most of them missing'] = written(b'ab', lens=[[20] * 4, [size] * 4])
    # A code no table has is a fault only once 21 bits are there to read; with 20 left the file is
    # cut short. A selector more moves the place by one bit, so some cut leaves exactly 20.
    for extra in range(8):
        cases[f'a code not in the table, {extra} selectors more'] = written(b'ab', lens=[[20] * 4] * 2, ones=40, extra=extra)
    for name, data in cases.items():
        want = z.verdict(data)
        if want[0] == 'ok' and not name.startswith('codes'):
            sys.exit(f'{name}: libbzip2 accepts it')
        run.add('b7-broken', name, 'plain', data, want)
        for k in range(1, len(data)):
            run.add('b7-broken', f'{name}, cut at {k}', 'plain', data[:k], z.verdict(data[:k]))
    # Tables that stand, then random bits where the symbols go.
    rng = random.Random(1012)
    for k in range(400):
        lens = [[rng.randint(1, rng.choice((3, 6, 12, 20))) for _ in range(alpha)] for _ in range(2)]
        data = written(block, lens=lens) if k % 2 else written(block)
        data = data[:rng.randrange(60, len(data))] + rng.randbytes(120)
        run.add('b7-broken', f'random symbols {k}', 'plain', data, z.verdict(data))


def limit(run, z):
    """b8."""
    for level in (1, 9):
        for n, want in ((CAP, ok(bytes(CAP))), (CAP + 1, ('limit',)), (64 << 20, ('limit',))):
            run.add('b8-limit', f'{n} zeros level {level}', 'cap', z.compress(bytes(n), level), want)
    run.add('b8-limit', '64 MiB without a cap', 'plain', z.compress(bytes(64 << 20)), ok(bytes(64 << 20)))
    run.add('b8-limit', 'two streams within the cap each', 'cap', z.compress(bytes(40000)) * 2, ('limit',))
    run.add('b8-limit', 'two streams at the cap', 'cap', z.compress(bytes(CAP // 2)) * 2, ok(bytes(CAP)))


def large(run, z, corpus):
    """b9."""
    for f in sorted(corpus.iterdir()):
        raw = f.read_bytes()
        run.add('b9-large', f'{f.name} ({len(raw)} bytes)', 'plain', z.compress(raw), ok(raw))
    raw = (corpus / 'xml').read_bytes()
    run.add('b9-large', 'xml level 1', 'plain', z.compress(raw, 1), ok(raw))


def many(run, z):
    """b10."""
    run.stacks['plain:stack'] = '2M'
    one = z.compress(b'a', 1)
    bits = f'{int.from_bytes(one, "big"):0{8 * len(one)}b}'
    mark = f'{0x177245385090:048b}'
    block = bits[32:bits.rindex(mark)]
    check = int(block[48:80], 2)
    for n in (1000, 10000, 100000):
        total = 0
        for _ in range(n):
            total = ((total << 1 | total >> 31) & 0xffffffff) ^ check
        # Eight blocks end on a byte.
        w = Bits()
        w.put(int(mark, 2), 48)
        w.put(total, 32)
        data = one[:4] + int(block * 8, 2).to_bytes(len(block), 'big') * (n // 8) + w.bytes()
        want = ok(b'a' * n)
        if z.verdict(data) != want:
            sys.exit(f'{n} blocks: libbzip2 says {z.verdict(data)}, not {want}')
        run.add('b10-many', f'{n} blocks in a stream', 'plain:stack', data, want)
        run.add('b10-many', f'{n} streams', 'plain:stack', one * n, want)


def main():
    cli, judge, source, corpus, work = sys.argv[1:6]
    result = sys.argv[sys.argv.index('--result') + 1] if '--result' in sys.argv else None
    source, corpus = Path(source), Path(corpus)
    z = Bzip2(Path(judge))
    print(f'judge: libbzip2 {z.lib.BZ2_bzlibVersion().decode()}')
    run = Run(cli, work)
    rnums = shipped(run, source)
    levels(run, z, corpus)
    text = (corpus / 'dickens').read_bytes()
    randomised(run, z, rnums, text)
    odd_codes(run, z, text)
    edges(run, z)
    damaged(run, z, small_files(z, corpus, rnums))
    several(run, z, corpus)
    broken(run, z)
    limit(run, z)
    large(run, z, corpus)
    many(run, z)
    run.finish(f'libbzip2 {z.lib.BZ2_bzlibVersion().decode().split(",")[0]}, which this port follows', result)


if __name__ == '__main__':
    main()
