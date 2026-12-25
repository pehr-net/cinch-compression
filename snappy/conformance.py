"""The conformance run of snappy/, judged by libsnappy through python-snappy.

    python3 -I snappy/conformance.py CLI TESTDATA CORPUS WORK [--result PATH]

CLI is snappy/cli.cinch built; TESTDATA is google/snappy's testdata/ at its pin (upstream.json),
read in place; CORPUS the Silesia files directory; WORK a directory this run fills with the
streams it hands CLI (a cache: tagged, replaced on every run). Runs on the VM, in the build
sandbox, through the porting kit's `snappy-conformance` step (steps/snappy-conformance.sh).

libsnappy says only whether a block is good, so a refusal agrees with it whatever the reason
given, except where the section names one. The sections, for the block format:

  b1. testdata: google/snappy's own files, compressed by libsnappy, must decompress to
      themselves; its three corrupt files (baddata) must be refused.
  b2. made: corpus slices and random bytes of every length to 80 and around each power of two,
      runs and short periods, compressed by libsnappy.
  b3. elements: streams this file writes: every literal length form, every copy form, distances
      1 to 40 against lengths 1 to 64, the output's last bytes a copy or a literal of each
      length, so the copies near the end of the buffer are met.
  b4. truncated: every prefix of small streams; judged by libsnappy.
  b5. changed: each byte of small streams set to several values; judged by libsnappy.
  b6. random: random element streams, good and bad; judged by libsnappy.
  b7. headers: lengths of every varint size, overlong, unended and past 32 bits, and claims the
      input cannot meet; judged by libsnappy, and each length read alone by the format's rule. A
      claim of up to 4 GiB must be refused, and quickly.
  b8. limit: blocks of 65536 and 65537 bytes read with a 65536-byte cap.
  b9. large: whole Silesia files.
  b10. distances: matches at distance zero, one past the block's start and further, first or after
      a literal, in every form that can say it, and the furthest one allowed beside them; judged
      by libsnappy, whose verdict must be the format's.

The framing format, whose reference is a description without code, so its verdicts are the
description's (framing_format.txt); good streams are made by python-snappy as well:

  f1. made: python-snappy's streams, and this file's, must decompress to their input.
  f2. chunks: padding, skippable and unskippable chunk types, repeated identifiers, the size
      limits, chunks too short, lengths that do not end, a missing identifier, a wrong
      checksum.
  f3. truncated and changed: every prefix and every byte changed of a small stream: a prefix
      that ends at a chunk is a whole stream; a changed stream never decompresses to other bytes.
  f4. limit: 65536 and 65537 bytes read with a 65536-byte cap.
  f5. distances: a chunk whose match reaches into the chunk before it, or has distance zero, with
      the checksum of what a decoder without that test would write.

Compression, judged by what libsnappy and python-snappy make of our output:

  c1. blocks: every input of b2, matches that end around a chunk's end, a literal past 16 MiB and
      whole Silesia files, compressed by us, must decompress to the input in libsnappy, and be no longer than the format's bound.
  c2. frames: the same through python-snappy's stream reader, whole files to their first 4 MiB.

python-snappy 0.5's own CRC-32C crashes on Python 3.14, so its stream reader and writer are given
this file's, which the published check value of "123456789" is held against first.
"""

import argparse
import random
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import snappy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'steps'))
from cases import Run, batches, ok

REFUSED = ('refused', None)
CAP = 65536
# What python-snappy raises for a block or stream libsnappy finds bad.
REFUSALS = (snappy.UncompressError, snappy._snappy.CompressedLengthError, ValueError, MemoryError)


def agrees(got, want):
    if want == REFUSED:
        return got[0] in ('refused', 'truncated')
    return got == want


def verdict(data):
    """libsnappy's verdict on the block `data`.

    python-snappy allocates the length a block claims before reading it, so a claim past 16 MiB
    that the format cannot meet (its best element makes 64 bytes of 3) is refused here without
    asking it.
    """
    claim = sum((b & 127) << 7 * i for i, b in enumerate(data[:5]) if all(c > 127 for c in data[:i]))
    if claim > 1 << 24 and claim * 3 > len(data) * 64:
        return REFUSED
    try:
        return ok(snappy.uncompress(data))
    except REFUSALS:
        return REFUSED


def stated(z):
    """The length block `z` states, as text, by the format's rule: at most five bytes and 32 bits."""
    n = 0
    for i, b in enumerate(z[:5]):
        n |= (b & 127) << 7 * i
        if b < 128:
            return ok(str(n).encode()) if n < 1 << 32 else REFUSED
    return REFUSED


def varint(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def literal(raw, form=0):
    """A literal element; `form` bytes hold its length (0: the shortest form)."""
    n = len(raw) - 1
    if form == 0 and n < 60:
        return bytes([n << 2]) + raw
    form = form or (n.bit_length() + 7) // 8
    return bytes([(59 + form) << 2]) + n.to_bytes(form, 'little') + raw


def copy(dist, n, form):
    if form == 1:
        return bytes([1 | (n - 4) << 2 | (dist >> 8) << 5, dist & 255])
    return bytes([form | (n - 1) << 2]) + dist.to_bytes(2 if form == 2 else 4, 'little')


class Stream:
    """A block and the output it stands for, an element at a time."""

    def __init__(self):
        self.body, self.out = bytearray(), bytearray()

    def lit(self, raw, form=0):
        self.body += literal(raw, form)
        self.out += raw
        return self

    def copy(self, dist, n, form):
        self.body += copy(dist, n, form)
        for _ in range(n):
            self.out.append(self.out[-dist])
        return self

    def block(self, claim=None):
        return varint(len(self.out) if claim is None else claim) + bytes(self.body)


def forms(dist, n):
    return [f for f in (1, 2, 3) if (f != 1 or (4 <= n <= 11 and dist < 2048)) and (f != 2 or dist < 65536)]


def testdata(run, folder):
    for p in sorted(Path(folder).iterdir()):
        raw = p.read_bytes()
        if p.name.startswith('baddata'):
            run.add('b1-testdata', p.name, 'block', raw, REFUSED)
        else:
            run.add('b1-testdata', p.name, 'block', snappy.compress(raw), ok(raw))


def samples(rng, corpus):
    """Named inputs of many lengths and kinds."""
    text = (corpus / 'dickens').read_bytes()[:300000]
    binary = (corpus / 'x-ray').read_bytes()[:300000]
    lengths = [*range(81), *(1 << k + 7 | d for k in range(11) for d in (0, 1)), *((1 << k) - 1 for k in range(7, 18))]
    for n in lengths:
        at = rng.randrange(len(text) - n)
        yield f'text {n}', text[at:at + n]
        yield f'binary {n}', binary[at:at + n]
        yield f'random {n}', rng.randbytes(n)
        yield f'run {n}', b'a' * n
        period = rng.randrange(2, 24)
        yield f'period {period} {n}', (rng.randbytes(period) * (n // period + 1))[:n]


def elements(run, rng):
    s = 'b3-elements'
    for n in [*range(1, 131), 255, 256, 257, 1000, 65535, 65536, 65537]:
        raw = rng.randbytes(n)
        for form in range(5):
            if form == 0 or n - 1 < 256 ** form:
                run.add(s, f'literal {n} form {form}', 'block', Stream().lit(raw, form).block(), ok(raw))
    big = 256 ** 3 + 5
    raw = rng.randbytes(1000) * (big // 1000 + 1)
    run.add(s, 'literal of four length bytes', 'block', Stream().lit(raw[:big]).block(), ok(raw[:big]))
    for dist in [*range(1, 41), 255, 256, 2047, 2048, 65535, 65536, 70000]:
        base = rng.randbytes(dist + 3)
        for n in range(1, 65):
            for form in forms(dist, n):
                t = Stream().lit(base).copy(dist, n, form)
                run.add(s, f'copy {n} at {dist} form {form}, last', 'block', t.block(), ok(t.out))
                if dist <= 40:
                    t.lit(rng.randbytes(1 + (n + dist) % 24))
                    run.add(s, f'copy {n} at {dist} form {form}, then a literal', 'block', t.block(), ok(t.out))


def random_stream(rng, faults):
    t = Stream()
    for _ in range(rng.randrange(1, 30)):
        if not t.out or rng.random() < 0.4:
            t.lit(rng.randbytes(rng.choice((1, 3, 15, 16, 17, 40, 61, 70, 130, 300))))
        else:
            dist = min(len(t.out), rng.choice((1, 2, 3, 5, 7, 8, 9, 15, 16, 17, 100, len(t.out))))
            n = rng.randrange(1, 65)
            t.copy(dist, n, rng.choice(forms(dist, n)))
    if not faults:
        return t.block()
    body, claim = t.body, len(t.out)
    kind = rng.randrange(5)
    if kind == 0:
        claim += rng.choice((-1, 1, -16, 16))
    elif kind == 1:
        body += copy(0, 5, 2)
        claim += 5
    elif kind == 2:
        body += copy(claim + rng.choice((1, 2, 1000)), 9, 3)
        claim += 9
    elif kind == 3:
        body += copy(1, 64, 2)
    else:
        body += bytes([(59 + rng.randrange(1, 5)) << 2]) + rng.randbytes(rng.randrange(5))
    return varint(max(claim, 0)) + bytes(body)


def distances(run):
    """Each block is whole but for the distance: the length it states is what it would make."""
    for held in (0, 1, 7, 8, 15, 16, 17, 40, 300):
        raw = bytes(range(1, 251)) * 2
        for dist in sorted({0, held, held + 1, held + 2, held + 16, held + 1000}):
            for n in (4, 11, 20, 64):
                for form in forms(dist, n):
                    good = 1 <= dist <= held
                    t = Stream()
                    if held:
                        t.lit(raw[:held])
                    if good:
                        z, want = t.copy(dist, n, form).block(), ok(t.out)
                    else:
                        z, want = varint(held + n) + bytes(t.body) + copy(dist, n, form), REFUSED
                    if verdict(z) != want:
                        sys.exit(f'libsnappy does not agree on distance {dist} after {held} bytes')
                    run.add('b10-distances', f'copy {n} at {dist} after {held} bytes, form {form}', 'block', z, want)


def block_cases(run, folder, corpus, rng):
    testdata(run, folder)
    for name, raw in samples(rng, corpus):
        run.add('b2-made', name, 'block', snappy.compress(raw), ok(raw))
    elements(run, rng)
    small = [Stream().lit(b'abcdefgh').copy(3, 20, 2).copy(8, 9, 1).lit(b'x' * 70).copy(90, 64, 3).block(),
             snappy.compress((corpus / 'xml').read_bytes()[:600]), snappy.compress(b'ab' * 200), snappy.compress(rng.randbytes(90))]
    for i, z in enumerate(small):
        for n in range(len(z)):
            run.add('b4-truncated', f'stream {i} to {n}', 'block', z[:n], verdict(z[:n]))
            for v in {0, 255, z[n] ^ 1, z[n] ^ 4, z[n] ^ 128, z[n] ^ 3, rng.randrange(256)} - {z[n]}:
                bad = z[:n] + bytes([v]) + z[n + 1:]
                run.add('b5-changed', f'stream {i} byte {n} to {v}', 'block', bad, verdict(bad))
    for i in range(4000):
        z = random_stream(rng, i % 2)
        run.add('b6-random', f'{i}', 'block', z, verdict(z))
    for name, z in [('empty input', b''), ('zero', b'\0'), ('zero and an element', b'\0\0a'), ('overlong zero', b'\x80\0'),
                    ('five bytes of zero', b'\x80\x80\x80\x80\0'), ('six bytes', b'\x80\x80\x80\x80\x80\0'),
                    ('fifth byte 15', b'\xff\xff\xff\xff\x0f'), ('fifth byte 16', b'\xff\xff\xff\xff\x10'),
                    ('unended', b'\xff\xff'),
                    *((f'unended after {k}', b'\x80' * k) for k in range(1, 5)), ('4 GiB claimed', varint(2 ** 32 - 1) + literal(b'a')),
                    ('1 GiB claimed', varint(2 ** 30) + literal(b'a') + copy(1, 64, 2) * 1000),
                    ('overlong length', b'\x81\x80\0' + literal(b'a')),
                    *((f'most from {k} copies', Stream().lit(b'a').block(1 + 64 * k) + copy(1, 64, 2) * k) for k in (1, 2, 50, 5000))]:
        run.add('b7-headers', name, 'block', z, verdict(z))
        run.add('b7-headers', f'{name}, the length alone', 'length', z, stated(z))
    for n, want in ((CAP, None), (CAP + 1, ('limit',))):
        raw = b'z' * n
        run.add('b8-limit', f'{n} bytes', 'block-cap', snappy.compress(raw), want or ok(raw))
    distances(run)
    for p in sorted(corpus.iterdir()):
        if p.is_file():
            raw = p.read_bytes()
            run.add('b9-large', p.name, 'block', snappy.compress(raw), ok(raw))


IDENT = b'\xff\x06\x00\x00sNaPpY'


def masked_crc32c(data, table=[]):  # noqa: B006 -- the table is made once
    if not table:
        for i in range(256):
            c = i
            for _ in range(8):
                c = c >> 1 ^ (0x82F63B78 if c & 1 else 0)
            table.append(c)
    c = 0xffffffff
    for b in data:
        c = c >> 8 ^ table[(c ^ b) & 255]
    c ^= 0xffffffff
    return ((c >> 15 | c << 17 & 0xffffffff) + 0xa282ead8) & 0xffffffff


def lend_checksum():
    raw = (masked_crc32c(b'123456789') - 0xa282ead8) & 0xffffffff
    if (raw << 15 | raw >> 17) & 0xffffffff != 0xe3069283:
        sys.exit('masked_crc32c is wrong')
    snappy.snappy._masked_crc32c = masked_crc32c


def chunk(kind, body):
    return bytes([kind]) + len(body).to_bytes(3, 'little') + body


def data_chunk(raw, packed, total=None):
    total = masked_crc32c(raw) if total is None else total
    return chunk(0 if packed else 1, total.to_bytes(4, 'little') + (snappy.compress(raw) if packed else raw))


def frame_distances(run):
    """A second chunk whose match reaches into the first, or stands still, under each checksum a
    decoder without the test could find right: of the first chunk's bytes, and of zeros."""
    first = bytes(range(1, 73))
    for held in (0, 5, 20):
        own = b'x' * held
        for dist in (0, held + 1, held + 8):
            for n in (4, 8, 20):
                made = bytearray(first + own)
                for _ in range(n):
                    made.append(made[-dist] if dist else 0)
                for tail in {bytes(made[len(first):]), own + bytes(n)}:
                    block = varint(held + n) + (literal(own) if held else b'') + copy(dist, n, 2)
                    z = IDENT + data_chunk(first, True) + chunk(0, masked_crc32c(tail).to_bytes(4, 'little') + block)
                    run.add('f5-distances', f'copy {n} at {dist} after {held} of the chunk, {tail[held:held + 4].hex()}', 'frame', z, REFUSED)


def frame_cases(run, corpus, rng):
    for name, raw in samples(rng, corpus):
        if len(raw) % 3 == 0 or len(raw) > 60000:
            c = snappy.StreamCompressor()
            run.add('f1-made', f'python-snappy {name}', 'frame', c.add_chunk(raw) or IDENT, ok(raw))
    a, b = b'abcdefgh' * 9, rng.randbytes(50)
    good = IDENT + data_chunk(a, True) + data_chunk(b, False)
    s = 'f2-chunks'
    big = b'q' * 65536
    empty = masked_crc32c(b'').to_bytes(4, 'little')
    for name, z, want in [
            ('identifier alone', IDENT, ok(b'')), ('two chunks', good, ok(a + b)),
            ('joined streams', good + good, ok(a + b + a + b)),
            ('padding', IDENT + chunk(0xfe, bytes(30)) + good[10:], ok(a + b)),
            ('padding that is not zero', good + chunk(0xfe, b'xyz'), ok(a + b)),
            ('empty padding', good + chunk(0xfe, b''), ok(a + b)),
            *((f'skippable {k:#x}', good[:10] + chunk(k, b'later') + good[10:], ok(a + b)) for k in range(0x80, 0xfe)),
            *((f'unskippable {k:#x}', good + chunk(k, b'later'), REFUSED) for k in range(2, 0x80)),
            *((f'unskippable {k:#x} around a whole empty block', good + chunk(k, empty + b'\0'), REFUSED) for k in (2, 0x7f)),
            *((f'length unended after {k}, and a chunk behind it', IDENT + chunk(0, empty + b'\x80' * k) + chunk(0, empty + b'\0'), REFUSED) for k in range(1, 5)),
            ('length unended, and the stream', IDENT + chunk(0, empty + b'\x80'), REFUSED),
            ('empty input', b'', REFUSED), ('no identifier', good[10:], REFUSED),
            ('padding before the identifier', chunk(0xfe, b'') + good, REFUSED),
            ('identifier of other bytes', b'\xff\x06\x00\x00sNaPpy' + good[10:], REFUSED),
            ('identifier too long', chunk(0xff, b'sNaPpYY') + good[10:], REFUSED),
            ('second identifier too short', good + chunk(0xff, b'sNaPp'), REFUSED),
            ('compressed, 65536 bytes', IDENT + data_chunk(big, True), ok(big)),
            ('stored, 65536 bytes', IDENT + data_chunk(big, False), ok(big)),
            ('compressed, 65537 bytes', IDENT + data_chunk(big + b'q', True), REFUSED),
            ('stored, 65537 bytes', IDENT + data_chunk(big + b'q', False), REFUSED),
            ('compressed, no bytes', IDENT + data_chunk(b'', True), ok(b'')), ('stored, no bytes', IDENT + data_chunk(b'', False), ok(b'')),
            *((f'type {k}, {n} bytes of checksum', IDENT + chunk(k, bytes(n)), REFUSED) for k in (0, 1) for n in range(4)),
            ('compressed, no block', IDENT + chunk(0, bytes(4)), REFUSED),
            *((f'packed {p}, checksum off by a bit', IDENT + data_chunk(a, p, masked_crc32c(a) ^ 1 << k), REFUSED) for p in (True, False) for k in (0, 7, 8, 16, 31)),
            ('copy into the chunk before', IDENT + data_chunk(a, True) + chunk(0, masked_crc32c(a[:8]).to_bytes(4, 'little') + varint(8) + copy(8, 8, 2)), REFUSED)]:
        run.add(s, name, 'frame', z, want)
    ends = {10: ok(b''), 10 + len(data_chunk(a, True)): ok(a)}
    for n in range(len(good)):
        run.add('f3-damaged', f'to {n}', 'frame', good[:n], ends.get(n, REFUSED))
    for n in range(14, len(good)):
        kind_or_length = n in {*range(10, 14), *range(10 + len(data_chunk(a, True)), 14 + len(data_chunk(a, True)))}
        if not kind_or_length:
            run.add('f3-damaged', f'byte {n}', 'frame', good[:n] + bytes([good[n] ^ 32]) + good[n + 1:], REFUSED)
    frame_distances(run)
    for n, want in ((CAP, None), (CAP + 1, ('limit',))):
        raw = b'z' * n
        run.add('f4-limit', f'{n} bytes', 'frame-cap', snappy.StreamCompressor().add_chunk(raw), want or ok(raw))


def unframe(z):
    d = snappy.StreamDecompressor()
    out = d.decompress(z)
    d.flush()
    return out


def bound(n):
    return 32 + n + n // 6


def edges(rng):
    """Inputs that meet the compressor's own edges: matches that end just past a chunk's 65,536
    bytes, which a frame must cut there; matches of the lengths where the form of a copy changes,
    from exactly the distances where it changes; and a literal whose length takes four bytes."""
    held = rng.randbytes(100)
    for before in range(17, 25):
        for past in range(9):
            same = held[:before + past]
            yield f'match to {past} past a chunk, from {before} before', (
                held + b'a' * (CAP - len(held) - before) + same + bytes([held[len(same)] ^ 1]) + rng.randbytes(40))
    held = rng.randbytes(81)
    for dist in (2047, 2048, 2049, CAP - 1, CAP, CAP + 1):
        for n in (4, 5, 11, 12, 13, *range(60, 81)):
            # The run between is one match, so the search is at every position again after it.
            yield f'match of {n}, {dist} back', (
                held + b'a' * (dist - len(held)) + held[:n] + bytes([held[n] ^ 1]) + rng.randbytes(40))
    yield 'random, past 16 MiB', rng.randbytes((1 << 24) + 5)


def made_by_us(cli, work, corpus, rng):
    """Compress with CLI, read with libsnappy; per section, the count and the failures."""
    inputs = [*samples(rng, corpus), *edges(rng), *((p.name, p.read_bytes()) for p in sorted(corpus.iterdir()) if p.is_file())]
    sections = {}
    for section, mode, read in (('c1-blocks', 'to-block', snappy.uncompress), ('c2-frames', 'to-frame', unframe)):
        folder = work / section
        folder.mkdir()
        items = []
        for i, (_name, whole) in enumerate(inputs):
            raw = whole if mode == 'to-block' else whole[:1 << 22]
            path = folder / f'{i:06d}'
            path.write_bytes(raw)
            items.append((i, path))
        fails, theirs, ours = [], 0, 0
        for batch in batches(items):
            subprocess.run([cli, mode, *(str(p) for _, p in batch)], capture_output=True, check=True, timeout=300)  # noqa: S603 -- our own program
            for i, path in batch:
                name, raw = inputs[i][0], path.read_bytes()
                z = Path(f'{path}.sz').read_bytes()
                try:
                    same = read(z) == raw
                except REFUSALS as e:
                    fails.append(f'{name}: refused, {e}')
                    continue
                if not same:
                    fails.append(f'{name}: other bytes')
                elif mode == 'to-block' and len(z) > bound(len(raw)):
                    fails.append(f'{name}: {len(z)} bytes for {len(raw)}')
                if len(raw) > 1 << 20 and not name.startswith('random'):
                    ours, theirs = ours + len(z), theirs + len(snappy.compress(raw))
        sections[section] = [len(items), fails]
        print(f'{section}: whole files to {ours} bytes; libsnappy, as blocks, {theirs}')
    return sections


class Both(Run):
    """A Run whose sections include what our compressor made."""

    def judge(self):
        return {**super().judge(), **self.more}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cli')
    ap.add_argument('testdata')
    ap.add_argument('corpus', type=Path)
    ap.add_argument('work')
    ap.add_argument('--result')
    a = ap.parse_args()
    lend_checksum()
    run = Both(a.cli, a.work, agrees)
    block_cases(run, a.testdata, a.corpus, random.Random(1))
    frame_cases(run, a.corpus, random.Random(2))
    run.more = made_by_us(a.cli, run.work, a.corpus, random.Random(3))
    run.finish(f'libsnappy, which this port follows, through python-snappy {version("python-snappy")}', a.result)


if __name__ == '__main__':
    main()
