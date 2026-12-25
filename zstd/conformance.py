"""The conformance run of zstd/decompress, judged by libzstd.

    python3 -I zstd/conformance.py CLI JUDGE TESTS CORPUS WORK [--result PATH]

CLI is zstd/cli.cinch built; JUDGE a directory with libzstd.so and decodecorpus, both built
from facebook/zstd at its pin (upstream.json, steps/zstd-conformance.sh); TESTS that checkout's
tests directory, read in place; CORPUS the Silesia files directory; WORK a directory this run
fills with the frames it hands CLI (a cache: tagged, replaced on every run). Runs on the VM, in
the build sandbox, through the porting kit's `zstd-conformance` step.

Every case is an input, the mode CLI reads it in, and the verdict expected of it: `ok` with the
output's length and CRC-32, `refused` with libzstd's message, or `limit`. The expected verdict
is libzstd's one-shot decoder's (ZSTD_decompress_usingDict), except where the input is made from
known bytes, which it must give back. The judge is built without libzstd's fast literal loop,
which, unlike its portable one, accepts a Huffman stream with bits left over. libzstd's "Destination buffer is too small" is read as
corruption: its buffer here has room for anything the input could hold, so it says that only of
a block that runs past the largest a frame may have.

  s1. golden: libzstd's own files, tests/golden-decompression (and -errors, refused with the
      message libzstd gives), and tests/golden-compression compressed at several levels.
  s2. levels: corpus slices, random bytes, runs and empty input at levels -7 to 22, with and
      without a checksum and a content size.
  s3. generated: frames from decodecorpus, which draws every block type, table mode and offset
      code at random, with and without a dictionary.
  s4. truncated: every prefix of small frames (a sample of the prefixes of larger ones).
  s5. corrupt: each byte of small frames changed in turn, three ways.
  s6. frames: several frames, skippable frames, and bytes after the last.
  s7. dictionaries: libzstd's dictionary files, one trained here and plain content; frames read
      with the right one, another, none, and one with a byte changed.
  s8. limit: 65536 and 65537 bytes of output, and 64 MiB, read with the 65536-byte cap.
  s9. large: every Silesia file whole at level 3, xml at level 19, and mozilla with long-distance
      matching in a 128 MiB window.
  s10. offsets: one match written by hand, its offset fresh or a repeat, reaching exactly the
      first byte of the output and one byte before it.
"""

import ctypes
import random
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'steps'))
from cases import Run, ok

CAP = 65536
CORRUPT = 'Data corruption detected'
ROOM = 8 << 20

# ZSTD_cParameter's numbers (lib/zstd.h).
LEVEL, WINDOW_LOG, LONG_DISTANCE, CONTENT_SIZE, CHECKSUM = 100, 101, 160, 200, 201


class Zstd:
    """libzstd through ctypes: its verdict on an input, and its compressor."""

    def __init__(self, path):
        z = self.z = ctypes.CDLL(str(path))
        size, ptr, num = ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int
        for name, result, args in (
                ('ZSTD_createCCtx', ptr, []),
                ('ZSTD_createDCtx', ptr, []),
                ('ZSTD_CCtx_reset', size, [ptr, num]),
                ('ZSTD_CCtx_setParameter', size, [ptr, num, num]),
                ('ZSTD_CCtx_loadDictionary', size, [ptr, ctypes.c_char_p, size]),
                ('ZSTD_compress2', size, [ptr, ptr, size, ctypes.c_char_p, size]),
                ('ZSTD_compressBound', size, [size]),
                ('ZSTD_decompress_usingDict', size, [ptr, ptr, size, ctypes.c_char_p, size, ctypes.c_char_p, size]),
                ('ZDICT_trainFromBuffer', size, [ptr, size, ctypes.c_char_p, ctypes.POINTER(size), ctypes.c_uint]),
                ('ZDICT_isError', ctypes.c_uint, [size]),
                ('ZSTD_isError', ctypes.c_uint, [size]),
                ('ZSTD_getErrorName', ctypes.c_char_p, [size]),
                ('ZSTD_versionString', ctypes.c_char_p, [])):
            f = getattr(z, name)
            f.restype, f.argtypes = result, args
        self.cctx, self.dctx = z.ZSTD_createCCtx(), z.ZSTD_createDCtx()
        self.room = ctypes.create_string_buffer(ROOM)

    def checked(self, n):
        if self.z.ZSTD_isError(n):
            sys.exit(f'libzstd: {self.z.ZSTD_getErrorName(n).decode()}')
        return n

    def compress(self, raw, level=3, zdict=None, **params):
        z = self.z
        z.ZSTD_CCtx_reset(self.cctx, 3)
        for key, value in {'level': level, **params}.items():
            number = {'level': LEVEL, 'window_log': WINDOW_LOG, 'long': LONG_DISTANCE, 'content_size': CONTENT_SIZE, 'checksum': CHECKSUM}[key]
            self.checked(z.ZSTD_CCtx_setParameter(self.cctx, number, value))
        if zdict is not None:
            self.checked(z.ZSTD_CCtx_loadDictionary(self.cctx, zdict, len(zdict)))
        out = ctypes.create_string_buffer(z.ZSTD_compressBound(len(raw)))
        n = self.checked(z.ZSTD_compress2(self.cctx, out, len(out), raw, len(raw)))
        data = ctypes.string_at(out, n)
        if zdict is None and len(raw) <= ROOM and self.verdict(data) != ok(raw):
            sys.exit(f'libzstd does not read back its own frame at level {level}')
        return data

    def verdict(self, data, zdict=b''):
        n = self.z.ZSTD_decompress_usingDict(self.dctx, self.room, ROOM, data, len(data), zdict, len(zdict))
        if self.z.ZSTD_isError(n):
            name = self.z.ZSTD_getErrorName(n).decode()
            return ('refused', CORRUPT if name == 'Destination buffer is too small' else name)
        return ok(ctypes.string_at(self.room, n))

    def train(self, samples, size):
        out = ctypes.create_string_buffer(size)
        sizes = (ctypes.c_size_t * len(samples))(*map(len, samples))
        n = self.z.ZDICT_trainFromBuffer(out, size, b''.join(samples), sizes, len(samples))
        if self.z.ZDICT_isError(n):
            sys.exit('libzstd: no dictionary from the samples')
        return out.raw[:n]


def golden(run, z, tests):
    """s1: libzstd's own files."""
    for d in ('golden-decompression', 'golden-decompression-errors'):
        files = sorted((tests / d).glob('*.zst'))
        if not files:
            sys.exit(f'{tests / d}: no files')
        for f in files:
            want = z.verdict(f.read_bytes())
            if (want[0] == 'ok') != (d == 'golden-decompression'):
                sys.exit(f'{f}: libzstd says {want}')
            run.add('s1-golden', f.name, 'plain', f.read_bytes(), want)
    for f in sorted((tests / 'golden-compression').iterdir()):
        raw = f.read_bytes()
        for level in (-5, 1, 3, 7, 13, 19):
            run.add('s1-golden', f'{f.name} level {level}', 'plain', z.compress(raw, level), ok(raw))


def levels(run, z, corpus):
    """s2: whole frames that must give back their input."""
    rng = random.Random(8878)
    text = (corpus / 'dickens').read_bytes()[:400000]
    samples = {'empty': b'', 'one': b'a', 'random': rng.randbytes(200000), 'zeros': bytes(300000), 'short': text[:100],
               'mixed': text[:40000] + rng.randbytes(40000) + text[40000:120000] + bytes(5000) + b'abc' * 9000 + rng.randbytes(300)}
    for name in ('dickens', 'xml', 'x-ray', 'ooffice', 'sao'):
        samples[name] = (corpus / name).read_bytes()[:400000]
    for name, raw in samples.items():
        for level in (-7, -1, 1, 2, 3, 4, 5, 6, 8, 10, 12, 13, 15, 16, 18, 19, 22):
            for checksum, content_size in ((0, 1), (1, 0)):
                data = z.compress(raw, level, checksum=checksum, content_size=content_size)
                run.add('s2-levels', f'{name} level {level} checksum {checksum} size {content_size}', 'plain', data, ok(raw))


def generated(run, judge):
    """s3: decodecorpus's frames."""
    for name, count, more in (('plain', 1500, []), ('dict', 500, ['--use-dict=20000'])):
        frames, raws = run.work / f'gen-{name}', run.work / f'gen-{name}-raw'
        frames.mkdir()
        raws.mkdir()
        subprocess.run([str(judge / 'decodecorpus'), f'-n{count}', '-s8878', *more, f'-p{frames}', f'-o{raws}'], check=True, capture_output=True)  # noqa: S603 -- built from the pin
        mode = 'plain'
        if name == 'dict':
            mode = 'dict:generated'
            run.dicts[mode] = frames / 'dictionary'
        for f in sorted(frames.glob('z*.zst')):
            run.add('s3-generated', f'{name} {f.stem}', mode, f.read_bytes(), ok((raws / f.stem).read_bytes()))


def small_frames(z, corpus):
    """Small frames for s4 and s5: raw, Huffman and FSE literals, one stream and four, RLE and
    predefined and described tables, a checksum, a dictionary's absence."""
    text = (corpus / 'xml').read_bytes()
    prose = (corpus / 'dickens').read_bytes()
    rng = random.Random(8879)
    raws = {'xml 3k': text[:3000], 'prose 250': prose[3000:3250], 'prose 2k': prose[9000:11000], 'random 300': rng.randbytes(300),
            'runs': bytes(1000) + b'ab' * 700 + text[9000:9600], 'skewed': bytes(rng.choices(b'abcd', (80, 10, 6, 4), k=1200))}
    return [(f'{name} level {level}', z.compress(raw, level, checksum=level % 2)) for name, raw in raws.items() for level in (-5, 1, 6, 19)]


def damaged(run, z, frames):
    """s4 and s5: prefixes, and changed bytes."""
    rng = random.Random(8880)
    for name, data in frames:
        n = len(data)
        cuts = range(n) if n <= 400 else sorted({*range(40), *range(n - 40, n), *rng.sample(range(n), 120)})
        for k in cuts:
            run.add('s4-truncated', f'{name} cut at {k}', 'plain', data[:k], z.verdict(data[:k]))
        places = range(n) if n <= 400 else sorted({*range(120), *range(n - 20, n), *rng.sample(range(n), 200)})
        for p in places:
            for flip in (1 << rng.randrange(8), 255, rng.randrange(1, 256)):
                b = bytearray(data)
                b[p] ^= flip
                b = bytes(b)
                run.add('s5-corrupt', f'{name} byte {p} flipped by {flip}', 'plain', b, z.verdict(b))


def several(run, z, corpus):
    """s6: more than one frame, skippable frames, trailing bytes."""
    text = (corpus / 'xml').read_bytes()
    a, b = z.compress(text[:5000]), z.compress(text[5000:200000], 1, checksum=1)
    skip = (0x184D2A53).to_bytes(4, 'little') + (7).to_bytes(4, 'little') + b'skipped'
    for name, data in {
            'two frames': a + b, 'a skippable frame between': a + skip + b, 'only a skippable frame': skip,
            'skippable first and last': skip + a + skip, 'an empty frame between': a + z.compress(b'') + b,
            'a byte after': a + b'x', 'four bytes after': a + b'abcd', 'junk after': a + b'junk, not a frame', 'zeros after': a + bytes(20),
            'a skippable header alone': a + skip[:8], 'a cut skippable header': skip[:6], 'a skippable frame too long': skip[:4] + b'\xff' * 4 + a,
            'nothing': b'', 'no frame': b'this is not a frame', 'four bytes': b'\x28\xb5\x2f\xfd'}.items():
        run.add('s6-frames', name, 'plain', data, z.verdict(data))


def dictionaries(run, z, tests, corpus):
    """s7: dictionaries."""
    text = (corpus / 'xml').read_bytes()
    samples = [text[i:i + 700] for i in range(0, 700000, 700)]
    dicts = {'trained': z.train(samples, 8192), 'content': text[1000000:1020000], 'tiny content': b'abcdefg'}
    dicts |= {f.name: f.read_bytes() for d in ('golden-dictionaries', 'dict-files') for f in sorted((tests / d).iterdir())}

    def use(key, zdict):
        mode = f'dict:{key}'
        if mode not in run.dicts:
            path = run.work / f'dict-{len(run.dicts)}.bin'
            path.write_bytes(zdict)
            run.dicts[mode] = path
        return mode

    raws = {'xml': text[1500000:1503000], 'long': text[2000000:2300000], 'empty': b''}
    for key, zdict in dicts.items():
        for name, raw in raws.items():
            for level in (1, 3, 19):
                data = z.compress(raw, level, zdict)
                run.add('s7-dictionaries', f'{name} level {level} with {key}', use(key, zdict), data, ok(raw))
                run.add('s7-dictionaries', f'{name} level {level} made with {key}, read with none', 'plain', data, z.verdict(data))
                other = 'content' if key != 'content' else 'trained'
                run.add('s7-dictionaries', f'{name} level {level} made with {key}, read with {other}', use(other, dicts[other]), data, z.verdict(data, dicts[other]))
    rng = random.Random(8881)
    zdict = dicts['trained']
    data = z.compress(raws['xml'], 3, zdict)
    for p in [*range(160), *(rng.sample(range(160, len(zdict)), 40))]:
        b = bytearray(zdict)
        b[p] ^= 1 << rng.randrange(8)
        b = bytes(b)
        run.add('s7-dictionaries', f'dictionary byte {p} changed', use(f'changed {p}', b), data, z.verdict(data, b))


def limit(run, z):
    """s8: the output cap."""
    for content_size in (0, 1):
        for n, want in ((CAP, ok(bytes(CAP))), (CAP + 1, ('limit',)), (64 << 20, ('limit',))):
            run.add('s8-limit', f'{n} zeros, content size {content_size}', 'cap', z.compress(bytes(n), 3, content_size=content_size), want)
        run.add('s8-limit', f'64 MiB without a cap, content size {content_size}', 'plain', z.compress(bytes(64 << 20), 3, content_size=content_size), ok(bytes(64 << 20)))
    run.add('s8-limit', 'two frames within the cap each', 'cap', z.compress(bytes(40000)) * 2, ('limit',))


def matched(before, literals, value, length):
    """A frame: `before` raw, then a block of `literals`, 17 at most, and one match of `length`, 3
    to 34, its Offset_Value `value` (RFC 8878 3.1.1.3.2.1.1)."""
    extra_bits = value.bit_length() - 1
    raw = b''.join((len(c) << 3).to_bytes(3, 'little') + c for c in (before[i:i + 65536] for i in range(0, len(before), 65536)))
    # Raw literals; one sequence; each code's table one symbol, so a state takes no bits.
    body = bytes([len(literals) << 3]) + literals + bytes([1, 0x54, min(len(literals), 16), extra_bits, length - 3])
    # Read from the end back: a 1 that marks it, which is `value`'s highest bit, then the offset's
    # extra bits, then the one that tells 17 literals from 16.
    bits, n = (value << 1 | len(literals) - 16, extra_bits + 1) if len(literals) > 15 else (value, extra_bits)
    body += bits.to_bytes(n // 8 + 1, 'little')
    return b'\x28\xb5\x2f\xfd\0' + bytes([17 - 10 << 3]) + raw + (len(body) << 3 | 5).to_bytes(3, 'little') + body


def offsets(run, z):
    """s10."""
    held = random.Random(10).randbytes(65600)
    seen = set()

    def one(name, before, literals, value, length):
        data = matched(before, literals, value, length)
        want = z.verdict(data)
        seen.add(want[0])
        run.add('s10-offsets', name, 'plain', data, want)
        return want[0]

    for reach in (*range(1, 34), 63, 64, 65, 127, 128, 255, 256, 257, 1023, 1024, 1025, 65535, 65536, 65537):
        for lits in (0, 1, 16, 17):
            if lits > reach:
                continue
            for length in (3, 8, 16, 17, 32, 34):
                for past in (0, 1):
                    got = one(f'{length} bytes from {reach + past} back, after {reach}, {lits} of them literals',
                              held[:reach - lits], held[reach - lits:reach], reach + past + 3, length)
                    if got != ('refused' if past else 'ok'):
                        sys.exit(f'a hand-written match, {reach + past} back after {reach}: libzstd says {got}')
    for reach in range(1, 10):
        for lits in (0, 1):
            for value in (1, 2, 3):
                one(f'repeat offset {value} after {reach}, {lits} of them literals', held[:reach - lits], held[reach - lits:reach], value, 3)
    if seen != {'ok', 'refused'}:
        sys.exit(f'the hand-written matches are not what they should be: {seen}')


def large(run, z, corpus):
    """s9: whole files."""
    for f in sorted(corpus.iterdir()):
        raw = f.read_bytes()
        run.add('s9-large', f'{f.name} ({len(raw)} bytes) level 3', 'plain', z.compress(raw, 3, checksum=1), ok(raw))
    raw = (corpus / 'xml').read_bytes()
    run.add('s9-large', 'xml level 19', 'plain', z.compress(raw, 19), ok(raw))
    raw = (corpus / 'mozilla').read_bytes()
    run.add('s9-large', 'mozilla, long distance', 'plain', z.compress(raw, 3, window_log=27, long=1), ok(raw))


def main():
    cli, judge, tests, corpus, work = sys.argv[1:6]
    result = sys.argv[sys.argv.index('--result') + 1] if '--result' in sys.argv else None
    judge, tests, corpus = Path(judge), Path(tests), Path(corpus)
    z = Zstd(judge / 'libzstd.so')
    print(f'judge: libzstd {z.z.ZSTD_versionString().decode()}')
    run = Run(cli, work)
    golden(run, z, tests)
    levels(run, z, corpus)
    generated(run, judge)
    damaged(run, z, small_frames(z, corpus))
    several(run, z, corpus)
    dictionaries(run, z, tests, corpus)
    limit(run, z)
    offsets(run, z)
    large(run, z, corpus)
    run.finish(f'libzstd {z.z.ZSTD_versionString().decode()}, which this port follows', result)


if __name__ == '__main__':
    main()
