"""The conformance run of lz4/block and lz4/frame, judged by liblz4 and lz4_flex.

    python3 -I lz4/conformance.py CLI LIBLZ4 JUDGE DATA CORPUS WORK [--result PATH]

CLI is lz4/cli.cinch built; LIBLZ4 the shared library and JUDGE lz4/judge, both built at their
pins (upstream.json, steps/lz4-conformance.sh); DATA liblz4's tests/data directory, read in
place; CORPUS the Silesia files directory; WORK a directory this run fills with the inputs it
hands CLI (a cache: tagged, replaced on every run). Runs on the VM, in the build sandbox,
through the porting kit's `lz4-conformance` step.

Every case is an input, the mode CLI reads it in, and the verdict expected of it: `ok` with the
output's length and CRC-32, `refused` with a message, `truncated` or `limit`. An input made from
known bytes must give them back. For any other:

  a raw block    is lz4_flex's to judge, message included: the block decoder follows it, and
                 liblz4 names no fault inside a block.
  a frame        is liblz4's (LZ4F_decompress), its error name included, except in a block it
                 refuses and lz4_flex does not (the format's end conditions, which a decoder may
                 leave unchecked), and in a match at distance 0, which liblz4 reads as zeros and
                 lz4_flex, as the format says, refuses.

  s1. vectors: lz4_flex's own block tests, liblz4's golden files, and frame headers with each
      field wrong.
  s2. blocks: corpus slices, random bytes, runs and empty input, as liblz4 compresses them fast
      and at HC levels, read with the exact size, with room to spare and one byte short.
  s3. frames: the same inputs at each block size, linked and independent, with and without
      each checksum and the content size, at several levels.
  s4. truncated: every prefix of small frames and blocks.
  s5. corrupt: each byte of small frames and blocks changed in turn, three ways.
  s6. joined: several frames, skippable frames, and bytes after the last.
  s7. dictionaries: blocks and frames read with the right one, another and none.
  s8. limit: 65536 and 65537 bytes of output, and 64 MiB, read with the 65536-byte cap; and
      content sizes, and a raw block's, that lie; and blocks of their frame's most and one byte more.
  s9. large: every Silesia file whole, at the fast level and HC level 9.
  s10. compressed: blocks and frames compressed by lz4/compress, byte for byte lz4_flex's: the
      inputs of s2 and s3, every length to 300, matches of the lengths and literals where a
      token's form changes, from the greatest distance and one past it, and Silesia files whole.
  s11. packed: frames compressed by lz4/compress with every option, whose header must say so,
      read back by liblz4 and then by lz4/frame.
  s12. offsets: matches written by hand whose distance is 0, or ends exactly at, or one past, the
      first byte a match may read: the output's, a dictionary's, an independent block's, a linked
      frame's, and a second frame's. One past must be refused though an earlier block or frame
      has a byte there.
  s13. memory: frames of under 64 bytes whose block claims up to its frame's most, 4 MiB, and is
      not there, read with SPARE bytes of address space more than an empty frame needs. A block
      of n bytes cannot hold more than 255 n, nor more than its frame's most; a reader that
      forgets the second asks for up to a gigabyte.
"""

import ctypes
import random
import re
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'steps'))
from cases import Run, ok, parse

CAP = 65536
# The address space s13 allows past an empty frame's: far above the 4 MiB a block can need, and
# below 255 times the least it claims, 2 MiB.
SPARE = 128 << 20
ROOM = 32 << 20
FAILED = ('refused', 'ERROR_decompressionFailed')
OFFSET_ZERO = ('refused', '0 is not a valid match offset')
CHANGES = (lambda b: b ^ 1, lambda b: b ^ 128, lambda b: 255 - b)


class Info(ctypes.Structure):
    """LZ4F_frameInfo_t."""

    _fields_ = [('block_size', ctypes.c_int), ('independent', ctypes.c_int), ('content_sum', ctypes.c_int), ('type', ctypes.c_int),
                ('content_size', ctypes.c_ulonglong), ('dict_id', ctypes.c_uint), ('block_sum', ctypes.c_int)]


class Prefs(ctypes.Structure):
    """LZ4F_preferences_t."""

    _fields_ = [('info', Info), ('level', ctypes.c_int), ('auto_flush', ctypes.c_uint), ('favor_speed', ctypes.c_uint),
                ('workers', ctypes.c_uint), ('reserved', ctypes.c_uint * 2)]


class Lz4:
    """liblz4 through ctypes: its verdict on a frame, and its compressors."""

    def __init__(self, path):
        z = self.z = ctypes.CDLL(str(path))
        size, ptr, num, raw = ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        psize = ctypes.POINTER(size)
        for name, result, args in (
                ('LZ4_versionString', raw, []),
                ('LZ4_compressBound', num, [num]),
                ('LZ4_compress_fast', num, [raw, ptr, num, num, num]),
                ('LZ4_compress_HC', num, [raw, ptr, num, num, num]),
                ('LZ4_createStream', ptr, []),
                ('LZ4_loadDict', num, [ptr, raw, num]),
                ('LZ4_compress_fast_continue', num, [ptr, raw, ptr, num, num, num]),
                ('LZ4_decompress_safe', num, [raw, ptr, num, num]),
                ('LZ4F_compressFrameBound', size, [size, ptr]),
                ('LZ4F_compressFrame', size, [ptr, size, raw, size, ptr]),
                ('LZ4F_createCompressionContext', size, [ctypes.POINTER(ptr), ctypes.c_uint]),
                ('LZ4F_createCDict', ptr, [raw, size]),
                ('LZ4F_compressFrame_usingCDict', size, [ptr, ptr, size, raw, size, ptr, ptr]),
                ('LZ4F_createDecompressionContext', size, [ctypes.POINTER(ptr), ctypes.c_uint]),
                ('LZ4F_resetDecompressionContext', None, [ptr]),
                ('LZ4F_decompress_usingDict', size, [ptr, ptr, psize, ptr, psize, raw, size, ptr]),
                ('LZ4F_isError', ctypes.c_uint, [size]),
                ('LZ4F_getErrorName', raw, [size])):
            f = getattr(z, name)
            f.restype, f.argtypes = result, args
        self.cctx, self.dctx, self.stream = ptr(), ptr(), z.LZ4_createStream()
        self.checked(z.LZ4F_createCompressionContext(ctypes.byref(self.cctx), 100))
        self.checked(z.LZ4F_createDecompressionContext(ctypes.byref(self.dctx), 100))
        self.room = ctypes.create_string_buffer(ROOM)

    def checked(self, n):
        if self.z.LZ4F_isError(n):
            sys.exit(f'liblz4: {self.z.LZ4F_getErrorName(n).decode()}')
        return n

    def block(self, raw, level=0, zdict=None):
        """`raw` as one block: the fast compressor at acceleration 1 to -level, or HC."""
        out = ctypes.create_string_buffer(self.z.LZ4_compressBound(len(raw)))
        if zdict is not None:
            self.z.LZ4_loadDict(self.stream, zdict, len(zdict))
            n = self.z.LZ4_compress_fast_continue(self.stream, raw, out, len(raw), len(out), 1)
        elif level > 0:
            n = self.z.LZ4_compress_HC(raw, out, len(raw), len(out), level)
        else:
            n = self.z.LZ4_compress_fast(raw, out, len(raw), len(out), max(1, -level))
        if n <= 0:
            sys.exit(f'liblz4: a block of {len(raw)} bytes at level {level} was not compressed')
        return out.raw[:n]

    def frame(self, raw, level=0, zdict=None, *, block_size=4, independent=0, content_sum=0, block_sum=0, sized=0, dict_id=0):
        prefs = Prefs(Info(block_size, independent, content_sum, 0, len(raw) if sized else 0, dict_id, block_sum), level)
        out = ctypes.create_string_buffer(self.z.LZ4F_compressFrameBound(len(raw), ctypes.byref(prefs)))
        if zdict is None:
            n = self.z.LZ4F_compressFrame(out, len(out), raw, len(raw), ctypes.byref(prefs))
        else:
            cdict = self.z.LZ4F_createCDict(zdict, len(zdict))
            n = self.z.LZ4F_compressFrame_usingCDict(self.cctx, out, len(out), raw, len(raw), cdict, ctypes.byref(prefs))
        return ctypes.string_at(out, self.checked(n))

    def verdict(self, data, zdict=b''):
        """LZ4F_decompress over every frame in `data`."""
        z, size = self.z, ctypes.c_size_t
        z.LZ4F_resetDecompressionContext(self.dctx)
        src = ctypes.create_string_buffer(data, len(data) + 1)
        at, op, hint = 0, 0, 1
        while at < len(data):
            took, gave = size(len(data) - at), size(ROOM - op)
            hint = z.LZ4F_decompress_usingDict(self.dctx, ctypes.byref(self.room, op), ctypes.byref(gave),
                                               ctypes.byref(src, at), ctypes.byref(took), zdict, len(zdict), None)
            if z.LZ4F_isError(hint):
                return ('refused', z.LZ4F_getErrorName(hint).decode())
            at, op = at + took.value, op + gave.value
            if op == ROOM:
                sys.exit('liblz4: the output filled its room')
            if not took.value and not gave.value:
                break
        return ('truncated',) if hint else ok(ctypes.string_at(self.room, op))


def flex(judge, mode, items, zdict=None):
    """lz4_flex's verdict on each of `items`."""
    pack = b''.join(struct.pack('<Q', len(d)) + d for d in items)
    r = subprocess.run([str(judge), mode, *([str(zdict)] if zdict else [])], input=pack, capture_output=True, check=False)  # noqa: S603 -- built from the pin
    lines = r.stdout.decode().splitlines()
    if r.returncode or len(lines) != len(items):
        sys.exit(f'lz4-judge {mode} exited {r.returncode} with {len(lines)} lines for {len(items)} inputs\n{r.stderr.decode()[-2000:]}')
    return [parse(line) for line in lines]


def frame_verdict(lib, crate):
    """What a frame should come to, from liblz4's verdict and lz4_flex's (the module's rule)."""
    if crate == OFFSET_ZERO:
        return FAILED
    if lib != FAILED or crate[0] == 'refused':
        return lib
    if crate[0].startswith('frame '):
        return ('refused', crate[0][len('frame '):])
    return crate


def sized(n, block):
    return struct.pack('<Q', n) + block


class Judged:
    """Inputs added to a run with the two judges' verdicts, asked in one call a section."""

    def __init__(self, run, lz4, judge):
        self.run, self.lz4, self.judge = run, lz4, judge

    def frames(self, section, items):
        crates = flex(self.judge, 'plain', [d for _, d in items])
        for (name, data), crate in zip(items, crates, strict=True):
            self.run.add(section, name, 'plain', data, frame_verdict(self.lz4.verdict(data), crate))

    def blocks(self, section, items, mode='block'):
        crates = flex(self.judge, mode.split(':')[0], [d for _, d in items], self.run.dicts.get(mode))
        for (name, data), crate in zip(items, crates, strict=True):
            self.run.add(section, name, mode, data, crate)


def vectors(run, j, data):
    """s1."""
    oob = 'the offset to copy is not contained in the decompressed buffer'
    end = 'expected another byte, found none'
    small = 'provided output is too small for the decompressed data, actual {}, expected {}'
    # lz4_flex 0.14.2, src/block/decompress_safe.rs, mod test.
    for name, size, block, want in (
            ('all_literal', 3, b'\x30a49', ok(b'a49')),
            ('incomplete_input empty', 255, b'', ('refused', end)),
            ('incomplete_input literal length', 255, b'\xf0', ('refused', end)),
            ('incomplete_input offset', 255, b'\x0f\0', ('refused', end)),
            ('incomplete_input match length', 255, b'\x0f\1\0', ('refused', end)),
            ('offset_oob literal', 4, b'\x40a\1\0', ('refused', 'literal is out of bounds of the input')),
            ('offset_oob literal output', 1, b'\x20aa\1\0', ('refused', small.format(1, 2))),
            ('offset_oob match output', 4, b'\x10a\1\0', ('refused', small.format(4, 5))),
            ('offset_oob hot loop', 256, b'\x0e\xff' + bytes(18), ('refused', oob)),
            ('offset_oob overlapping', 256, b'\x0f\1\0\1\x70' + bytes(7), ('refused', oob)),
            ('offset_oob non-overlapping', 256, b'\x40' + bytes(4) + b'\xff\0\x70' + bytes(7), ('refused', oob)),
            ('offset_0', 256, b'\x0e\0\0\x70' + bytes(7), OFFSET_ZERO)):
        run.add('s1-vectors', name, 'block', sized(size, block), want)
    run.dicts['block-dict:zeros'] = run.work / 'zeros.dict'
    run.dicts['block-dict:zeros'].write_bytes(bytes(250))
    run.add('s1-vectors', 'offset_oob dict', 'block-dict:zeros', sized(256, b'\x0e\xff\0\x70' + bytes(7)), ('refused', oob))
    for f in sorted((data / 'goldenSamples').glob('*.bin')):
        run.add('s1-vectors', f.name, 'plain', f.read_bytes(), j.lz4.verdict(f.read_bytes()))
    # Every FLG and BD byte over an empty frame, its header checksum left as the valid one's.
    base = j.lz4.frame(b'', content_sum=1)
    both = [(f'flg {v:02x}', base[:4] + bytes([v]) + base[5:]) for v in range(256)]
    both += [(f'bd {v:02x}', base[:5] + bytes([v]) + base[6:]) for v in range(256)]
    legacy = [('legacy', bytes.fromhex('02214c18') + sized(3, b'\x30a49')), ('empty', b'')]
    for name, d in both + legacy:
        run.add('s1-vectors', name, 'plain', d, j.lz4.verdict(d))


def samples(corpus):
    rng = random.Random(1804)
    text = (corpus / 'dickens').read_bytes()[:300000]
    out = {'one': b'a', 'twelve': b'a' * 12, 'thirteen': b'a' * 13, 'random': rng.randbytes(200000), 'zeros': bytes(300000), 'short': text[:100],
           'mixed': text[:40000] + rng.randbytes(40000) + text[40000:120000] + bytes(5000) + b'abc' * 9000 + rng.randbytes(300)}
    for p in range(2, 20):
        out[f'period {p}'] = rng.randbytes(p) * (1000 // p) + rng.randbytes(20)
    for name in ('dickens', 'xml', 'x-ray', 'ooffice', 'sao'):
        out[name] = (corpus / name).read_bytes()[:300000]
    return out


LEVELS = (-20, 0, 3, 9, 12)


def blocks(run, j, raws):
    """s2."""
    short = []
    for name, raw in raws.items():
        for level in LEVELS:
            b = j.lz4.block(raw, level)
            for more in (0, 1, 7, 40, 100000):
                run.add('s2-blocks', f'{name} level {level} room {more}', 'block', sized(len(raw) + more, b), ok(raw))
            short.append((f'{name} level {level} short', sized(len(raw) - 1, b)))
    j.blocks('s2-blocks', short)


def frames(run, j, raws):
    """s3."""
    for name, raw in {**raws, 'empty': b''}.items():
        for level in LEVELS:
            for i in range(16):
                how = {'block_size': 4 + i % 4, 'independent': i >> 2 & 1, 'content_sum': i >> 3, 'block_sum': i >> 1 & 1, 'sized': i & 1}
                run.add('s3-frames', f'{name} level {level} {how}', 'plain', j.lz4.frame(raw, level, **how), ok(raw))


def small_inputs(j, corpus):
    """Small frames and blocks for s4 and s5: short and long lengths, near and far matches, a
    stored block, two linked blocks, and every checksum."""
    xml = (corpus / 'xml').read_bytes()
    rng = random.Random(1805)
    raws = {'xml 900': xml[:900], 'random 60': rng.randbytes(60), 'runs': bytes(700) + b'ab' * 200 + xml[9000:9200],
            'literals': rng.randbytes(300) + bytes(40) + rng.randbytes(20)}
    fs = [(f'{name} {how}', j.lz4.frame(raw, level, **how)) for name, raw in raws.items()
          for level, how in ((0, {}), (9, {'independent': 1, 'content_sum': 1, 'sized': 1}), (0, {'block_sum': 1, 'content_sum': 1}))]
    bs = [(f'{name} level {level}', len(raw), j.lz4.block(raw, level)) for name, raw in raws.items() for level in (0, 9)]
    two = j.lz4.frame(bytes(65536) + xml[:600] + bytes(100))
    return [*fs, ('two blocks', two)], bs


def truncated(j, fs, bs):
    """s4."""
    j.frames('s4-truncated', [(f'{name} to {n}', d[:n]) for name, d in fs for n in range(1, len(d))])
    j.blocks('s4-truncated', [(f'{name} to {n}', sized(size, b[:n])) for name, size, b in bs for n in range(len(b))])


def corrupt(j, fs, bs):
    """s5."""
    def changed(d):
        for i, b in enumerate(d):
            for k, f in enumerate(CHANGES):
                yield f'byte {i} change {k}', d[:i] + bytes([f(b)]) + d[i + 1:]
    j.frames('s5-corrupt', [(f'{name} {what}', d) for name, whole in fs for what, d in changed(whole)])
    for room in (0, 64):
        j.blocks('s5-corrupt', [(f'{name} room {room} {what}', sized(size + room, b)) for name, size, whole in bs for what, b in changed(whole)])


def joined(run, j, raws):
    """s6."""
    a, b = raws['short'], raws['mixed']
    fa, fb = j.lz4.frame(a, content_sum=1), j.lz4.frame(b, 9, sized=1, block_size=5)
    skip = [struct.pack('<II', 0x184D2A50 + k, n) + bytes(range(n)) for k, n in ((0, 0), (7, 1), (15, 200))]
    for name, data, raw in (
            ('two', fa + fb, a + b), ('three', fb + fa + fb, b + a + b), ('skip first', skip[0] + fa, a), ('skip between', fa + skip[1] + fb, a + b),
            ('skip last', fa + skip[2], a), ('skips only', b''.join(skip), b''), ('empty between', fa + j.lz4.frame(b'') + fb, a + b)):
        run.add('s6-joined', name, 'plain', data, ok(raw))
    tails = [fa + t for t in (b'\0', b'\0' * 6, b'\0' * 7, b'\0' * 30, fa[:3], fa[:6], fa[:9], fa[:-1], skip[2][:4], skip[2][:7], skip[2][:-1], skip[0][:7])]
    for i, d in enumerate(tails):
        run.add('s6-joined', f'tail {i}', 'plain', d, j.lz4.verdict(d))


def dictionaries(run, j, corpus):
    """s7."""
    xml = (corpus / 'xml').read_bytes()
    dicts = {'near': xml[:20000], 'far': xml[:70000], 'tiny': xml[:9], 'other': (corpus / 'dickens').read_bytes()[:20000]}
    for name, d in dicts.items():
        path = run.work / f'{name}.dict'
        path.write_bytes(d)
        run.dicts[f'dict:{name}'] = run.dicts[f'block-dict:{name}'] = path
    raws = {'30k': xml[60000:90000], '200k': xml[60000:260000], '100': xml[500:600], 'in it': xml[19000:26000], 'zeros': bytes(500)}
    for name, d in dicts.items():
        wrong = []
        for rname, raw in raws.items():
            b = j.lz4.block(raw, zdict=d)
            run.add('s7-dictionaries', f'block {rname} {name}', f'block-dict:{name}', sized(len(raw), b), ok(raw))
            run.add('s7-dictionaries', f'block {rname} {name} room', f'block-dict:{name}', sized(len(raw) + 99, b), ok(raw))
            wrong.append((f'block {rname} {name} without', sized(len(raw), b)))
            j.blocks('s7-dictionaries', [(f'block {rname} {name} with tiny', sized(len(raw), b))], 'block-dict:tiny')
            for how in ({}, {'independent': 1}, {'content_sum': 1, 'sized': 1, 'dict_id': 77}, {'independent': 1, 'block_sum': 1, 'content_sum': 1}):
                f = j.lz4.frame(raw, 0, d, **how)
                run.add('s7-dictionaries', f'frame {rname} {name} {how}', f'dict:{name}', f, ok(raw))
                run.add('s7-dictionaries', f'frame {rname} {name} {how} without', 'plain', f, j.lz4.verdict(f))
                run.add('s7-dictionaries', f'frame {rname} {name} {how} with other', 'dict:other', f, j.lz4.verdict(f, dicts['other']))
        j.blocks('s7-dictionaries', wrong)


def limits(run, j, corpus):
    """s8."""
    text = (corpus / 'dickens').read_bytes()
    for how in ({}, {'sized': 1}, {'block_size': 7}, {'block_size': 7, 'independent': 1, 'sized': 1}):
        for name, raw in (('at', text[:CAP]), ('past', text[:CAP + 1]), ('bomb', bytes(64 << 20)), ('stored', random.Random(3).randbytes(CAP + 1))):
            run.add('s8-limit', f'{name} {how}', 'cap', j.lz4.frame(raw, **how), ok(raw) if len(raw) <= CAP else ('limit',))
    # Blocks that hold their frame's most, 65536 bytes, and one more: alone, and before a block
    # whose bytes leave the output room for it.
    j.frames('s8-limit', [(f'block of {n}, {len(after)} after', j.lz4.frame(b'')[:7] + struct.pack('<I', len(b)) + b + after + bytes(4))
                          for n in (CAP, CAP + 1) for b in (j.lz4.block(bytes(n)), j.lz4.block(text[:n]))
                          for after in (b'', struct.pack('<I', 100 | 1 << 31) + bytes(100))])
    # A raw block said to hold a tebibyte: the input is too short for it, so no such buffer is made.
    run.add('s8-limit', 'block size 1 << 40', 'block', sized(1 << 40, j.lz4.block(text[:9000])), ok(text[:9000]))
    # A content size changed, the header checksum made right again by search.
    whole = j.lz4.frame(text[:100000], sized=1, content_sum=1)
    for size in (1, 99999, 100001, 1 << 40, (1 << 64) - 1, 0):
        d = next(d for c in range(256) if (d := whole[:6] + struct.pack('<Q', size) + bytes([c]) + whole[15:])
                 and j.lz4.verdict(d) != ('refused', 'ERROR_headerChecksum_invalid'))
        run.add('s8-limit', f'content size {size}', 'plain', d, j.lz4.verdict(d))


def large(run, j, corpus):
    """s9."""
    for f in sorted(corpus.iterdir()):
        raw = f.read_bytes()
        run.add('s9-large', f'{f.name} fast', 'plain', j.lz4.frame(raw, block_size=7, sized=1, content_sum=1), ok(raw))
        run.add('s9-large', f'{f.name} level 9', 'plain', j.lz4.frame(raw, 9, independent=1), ok(raw))


def compressed(run, j, raws, corpus):
    """s10."""
    rng = random.Random(1806)
    mix = bytes(rng.choices(b'abcd', k=100)) + bytes(100) + rng.randbytes(100)
    items = [*raws.items(), *((f'length {n}', mix[-n:] if n % 2 else mix[:n]) for n in range(301))]
    # The run between is one match, so the search is at every position again after it.
    for dist in (65534, 65535, 65536, 65537):
        for lits, same in ((0, (4, 5, 18, 19, 20, 272, 273, 274, 275, 528, 529)), (14, (19,)), (15, (19,)), (16, (19,)), (269, (19,)), (270, (19,)), (271, (19,))):
            held = rng.randbytes(530)
            items += [(f'match of {n} from {dist} after {lits} literals',
                       held + bytes(dist - len(held) - lits) + rng.randbytes(lits) + held[:n] + bytes([held[n] ^ 1]) + rng.randbytes(40)) for n in same]
    # Around the change of hash and of block size, and a block that ends just past a cut.
    text = (corpus / 'xml').read_bytes()
    items += [(f'xml {n}', text[:n]) for n in (65534, 65535, 65536, 65537, 65548, 65549, 262144, 262145, 4194304, 4194305, 4194317)]
    items += [(name, (corpus / name).read_bytes()) for name in ('dickens', 'xml', 'x-ray', 'ooffice', 'sao', 'mozilla')]
    for mode in ('compress', 'compress-frame'):
        for (name, raw), want in zip(items, flex(j.judge, mode, [raw for _, raw in items]), strict=True):
            run.add('s10-compressed', f'{mode} {name}', mode, raw, want)


def packed(run, j, raws, corpus):
    """s11."""
    folder = run.work / 's11-inputs'
    folder.mkdir()
    some = {'empty': b'', 'twelve': raws['twelve'], 'short': raws['short'], 'mixed': raws['mixed'], 'random': raws['random'],
            'xml': (corpus / 'xml').read_bytes()[:600000]}
    made = []
    for name, raw in some.items():
        for option in range(128):
            if option & 7 < 5:
                path = folder / f'{name}-{option}'
                path.write_bytes(bytes([option]) + raw)
                made.append((path, option, raw))
    for i in range(0, len(made), 100):
        batch = [str(path) for path, _, _ in made[i:i + 100]]
        subprocess.run([str(run.cli), 'pack', *batch], check=True, capture_output=True, timeout=300)  # noqa: S603 -- our own program
    for path, option, raw in made:
        data = Path(f'{path}.lz4').read_bytes()
        flg = 64 | (0 if option & 8 else 32) | (option & 16) | (option & 32) >> 3 | (option & 64) >> 3
        size = (option & 7) + 3 if option & 7 else 7 if len(raw) > 262144 else 5 if len(raw) > 65536 else 4
        if data[4:6] != bytes([flg, size << 4]):
            sys.exit(f'{path.name}: header {data[4:6].hex()}, expected {flg:02x}{size << 4:02x}')
        said = j.lz4.verdict(data)
        if said != ok(raw):
            sys.exit(f'{path.name}: liblz4 reads our frame as {said}')
        run.add('s11-packed', path.name, 'plain', data, ok(raw))


def offsets(run, j):  # noqa: C901 -- a table of cases, a loop a kind
    """s12."""
    lits, tiny = b'xyz', run.dicts['block-dict:tiny'].stat().st_size

    def seq(dist, long):
        # Three literals, a match of 4 at `dist`, and the last literals: 40 take the decoder's
        # short way, 5 its long one.
        tail = b'\xf0\x19' + bytes(range(40)) if long else b'\x50tail.'
        return bytes([len(lits) << 4]) + lits + struct.pack('<H', dist) + tail

    # liblz4 marks a frame of one block independent whatever it is asked, so the flag is set here
    # and the header checksum found by search.
    magic = j.lz4.frame(b'')[:4]
    heads = [next(h for c in range(256) if j.lz4.verdict((h := magic + bytes([64 | ind << 5, 64, c])) + bytes(4)) == ok(b'')) for ind in (0, 1)]

    def frame(blocks, independent):
        return heads[independent] + b''.join(struct.pack('<I', len(b) | stored << 31) + b for b, stored in blocks) + bytes(4)

    first = bytes(range(100, 200))
    plain, after, with_dict, block, block_dict = [], [], [], [], []
    for long in (0, 1):
        size = 3 + 4 + (40 if long else 5)
        for dist, good in ((3, True), (4, False), (0, False), (65535, False)):
            block.append((f'block {dist} {long}', sized(size + 40 * long, seq(dist, long)), good))
            after += [(f'second frame {dist} {long} independent {ind}', frame([(first, 1)], ind), frame([(seq(dist, long), 0)], ind), good) for ind in (0, 1)]
        for dist, good in ((3, True), (4, False), (103, False), (104, False)):
            plain.append((f'independent block {dist} {long}', frame([(first, 1), (seq(dist, long), 0)], 1), good))
        for dist, good in ((4, True), (103, True), (104, False)):
            plain.append((f'linked block {dist} {long}', frame([(first, 1), (seq(dist, long), 0)], 0), good))
        for past, good in ((0, True), (1, False)):
            dist = len(lits) + tiny + past
            block_dict.append((f'block dict {dist} {long}', sized(size + 40 * long, seq(dist, long)), good))
            with_dict.append((f'frame dict {dist} {long}', frame([(seq(dist, long), 0)], 0), good))
            with_dict.append((f'independent block dict {dist} {long}', frame([(first, 1), (seq(dist, long), 0)], 1), good))
    before = len(run.cases)
    j.frames('s12-offsets', [(name, d) for name, d, _ in plain])
    j.blocks('s12-offsets', [(name, d) for name, d, _ in block])
    j.blocks('s12-offsets', [(name, d) for name, d, _ in block_dict], 'block-dict:tiny')
    # lz4_flex reads one frame, so it is asked of the second alone.
    for (name, one, two, _), crate in zip(after, flex(j.judge, 'plain', [two for _, _, two, _ in after]), strict=True):
        run.add('s12-offsets', name, 'plain', one + two, frame_verdict(j.lz4.verdict(one + two), crate))
    for name, d, _ in with_dict:
        run.add('s12-offsets', name, 'dict:tiny', d, j.lz4.verdict(d, run.dicts['dict:tiny'].read_bytes()))
    for case, (name, *_, good) in zip(run.cases[before:], plain + block + block_dict + after + with_dict, strict=True):
        if (case[4][0] == 'ok') != good:
            sys.exit(f'{name}: the judge says {case[4]}, and the distance is {"in" if good else "out of"} reach')


def memory(run, j):
    """s13."""
    least = run.space('plain', j.lz4.frame(b''))
    run.memory['plain:small'] = least + SPARE
    print(f's13: an empty frame takes {least >> 20} MiB of address space', flush=True)
    most = 4 << 20
    # The version, then linked or independent blocks, with and without each checksum; and block size 7.
    for flags in (0x40, 0x60, 0x50, 0x44, 0x74):
        start = struct.pack('<IBB', 0x184D2204, flags, 0x70)
        head = next(h for c in range(256) if (h := start + bytes([c])) and j.lz4.verdict(h + bytes(8)) != ('refused', 'ERROR_headerChecksum_invalid'))
        for claim in (most, most - 1, 1 << 21):
            for held in (0, 1, 28):
                d = head + struct.pack('<I', claim) + bytes(range(held))
                want = j.lz4.verdict(d)
                if want != ('truncated',):
                    sys.exit(f's13: liblz4 says {want} of a block of {claim} bytes with {held} there')
                run.add('s13-memory', f'flags {flags:#x}, a block of {claim} with {held} there', 'plain:small', d, want)


def gather(run, j, data, corpus):
    """Every case, with its verdict."""
    raws = samples(corpus)
    vectors(run, j, data)
    blocks(run, j, raws)
    frames(run, j, raws)
    fs, bs = small_inputs(j, corpus)
    truncated(j, fs, bs)
    corrupt(j, fs, bs)
    joined(run, j, raws)
    dictionaries(run, j, corpus)
    limits(run, j, corpus)
    large(run, j, corpus)
    compressed(run, j, raws, corpus)
    packed(run, j, raws, corpus)
    offsets(run, j)
    memory(run, j)


def main():
    cli, lib, judge, data, corpus, work = sys.argv[1:7]
    result = sys.argv[sys.argv.index('--result') + 1] if '--result' in sys.argv else None
    data, corpus = Path(data), Path(corpus)
    run = Run(cli, work)
    lz4 = Lz4(lib)
    gather(run, Judged(run, lz4, judge), data, corpus)
    crate = re.search(r'name = "lz4_flex"\nversion = "([^"]+)"', (Path(__file__).parent / 'judge/Cargo.lock').read_text())[1]
    run.finish(f'liblz4 {lz4.z.LZ4_versionString().decode()} and lz4_flex {crate}', result)


if __name__ == '__main__':
    main()
