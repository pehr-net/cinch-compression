"""The conformance run of deflate/inflate and its zlib and gzip framings, judged by zlib.

    python3 -I deflate/conformance.py CLI INFCOVER CORPUS WORK [--result PATH]

CLI is deflate/cli.cinch built; INFCOVER is test/infcover.c in zlib at its pin (upstream.json),
read in place; CORPUS the Silesia files directory; WORK a directory this run fills with the
streams it hands CLI (a cache: tagged, replaced on every run). Runs on the VM, in the build
sandbox, through the porting kit's `conformance` step (steps/conformance.sh).

Every case is a stream, the framing CLI reads it in, and the verdict expected of it: `ok` with
the output's length and CRC-32, `refused` with zlib's message, `truncated`, `limit` or `need
dictionary`. The expected verdict is zlib's, taken through Python's zlib module (which links
the system's zlib), except where a section says otherwise:

  s1. infcover: zlib's own coverage vectors. Each `try` names the message raw inflate must
      give (or, at -1, the one inflate with window bits 47 must give); each `try` without a
      message, and each `inf`, is judged by zlib's verdict on the same bytes.
  s2. blocks: corpus slices, random bytes and text mixed (stored and Huffman blocks in one
      stream), empty input, compressed at levels 0 to 9 and with every strategy (Z_FIXED gives
      fixed-code blocks, level 0 stored ones), in all three framings; gzip members joined,
      with zero padding between; must inflate to their input.
  s3. truncated: every prefix of small streams in each framing (a sample of the prefixes of
      larger ones); must agree with zlib, which sees each as unfinished.
  s4. corrupt: each byte of small streams changed in turn; must agree with zlib. A gzip file
      whose first member ends early leaves bytes that are not a member; zlib stops at the
      member, gzip(1) and Python's gzip module refuse the file, and so must we (any refusal).
  s5. limit: streams of 65536 and 65537 bytes of output, and a bomb of 64 MiB, read with
      the 65536-byte cap: the first inflates, the others are refused as `limit`.
  s6. dictionary: zlib streams with a preset dictionary, read with it, with another, and
      with none.
  s7. large: whole Silesia files of 10 MB and more (dickens, mozilla, webster) in all three
      framings, which text/zlib cannot inflate (it exhausts the stack past 5 to 10 MB:
      cinch-patch-series friction 50); must inflate to their input.
  s8. checks: streams made by hand to need one check of the decoder each, which no compressor's
      output does: every set of optional gzip header fields, whole and cut short; an invalid
      window size; too many length or distance symbols; code lengths whose own code is empty;
      a fault after the output has passed the cap, which must be refused as `limit`, before
      the fault is reached; and Adler-32 sums on each side of 65521. Judged by zlib, but for
      the cap, which zlib has not got.
  s9. distances: matches written by hand: every distance code at its least and greatest distance,
      reaching exactly the first byte of the output and one byte before it, at lengths where the
      length's code or the way of copying changes.

Prints each section's count and its failures (the first 20 of each), then a summary line, and
writes `{suite, passed, total, date, port_commit}` to PATH for the registry's tally
(cinch-ports README, "The registry"), with the sections beside; exits 1 when any case fails.
"""

import random
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'steps'))
from cases import Run, ok

CAP = 65536


def h2b(text):
    """infcover.c's h2b: hex digits, any other character ending a byte."""
    return bytes(int(t, 16) for t in re.findall(r'[0-9a-fA-F]+', text))


def literal(chunks):
    """A C string literal, its adjacent pieces joined."""
    return ''.join(re.findall(r'"([^"]*)"', chunks))


def infcover(path):
    """The `try` and `inf` calls in infcover.c."""
    text = Path(path).read_text()
    tries = [(h2b(literal(h)), name, int(err)) for h, name, err in
             re.findall(r'\btry\(\s*((?:"[^"]*"\s*)+),\s*"([^"]*)",\s*(-?\d+)\s*\)', text)]
    infs = [(h2b(literal(h)), name, int(win)) for h, name, _step, win, _len, _ret in
            re.findall(r'\binf\(\s*((?:"[^"]*"\s*)+),\s*"([^"]*)",\s*(\d+),\s*(-?\d+),\s*(\d+),\s*(\w+)\s*\)', text)]
    return tries, infs


WBITS = {'raw': -15, 'zlib': 15, 'gzip': 31, 'auto': 47, 'raw-cap': -15, 'zlib-cap': 15, 'gzip-cap': 31}


def zlib_verdict(data, mode, zdict=None):
    """zlib's verdict on `data` read in `mode`, and the bytes it left unread."""
    d = zlib.decompressobj(WBITS[mode], zdict=zdict) if zdict is not None else zlib.decompressobj(WBITS[mode])
    try:
        out = d.decompress(data)
    except zlib.error as e:
        m = re.match(r'Error (-?\d+) while decompressing data: (.*)', str(e))
        if m and m.group(1) == '-3':
            return ('refused', m.group(2)), b''
        if str(e).startswith('Error 2 '):
            return ('need dictionary',), b''
        return ('error', str(e)), b''
    if not d.eof:
        return ('truncated',), b''
    return ('ok', len(out), zlib.crc32(out)), d.unused_data


def expected(data, mode, zdict=None):
    """What deflate/cli must say of `data`: zlib's verdict, or for a gzip file with bytes
    after its member that are not padding, any refusal (`('refused', None)`)."""
    v, rest = zlib_verdict(data, mode, zdict)
    gz = mode.startswith('gzip') or (mode == 'auto' and data[:2] == b'\x1f\x8b')
    if v[0] == 'ok' and gz and rest.lstrip(b'\0'):
        return ('refused', None)
    return v


def agrees(got, want):
    if want == ('refused', None):
        return got[0] in ('refused', 'truncated')
    return got == want


def blocks(run, corpus):
    """s2: whole streams that must inflate to their input."""
    rng = random.Random(1951)
    text = (Path(corpus) / 'dickens').read_bytes()
    samples = {'empty': b'', 'one': b'a', 'random': rng.randbytes(70000),
               'mixed': text[:40000] + rng.randbytes(40000) + text[40000:120000] + bytes(5000) + rng.randbytes(300)}
    for name in ('dickens', 'xml', 'x-ray', 'ooffice'):
        samples[name] = (Path(corpus) / name).read_bytes()[:1 << 20]
    samples['xml-whole'] = (Path(corpus) / 'xml').read_bytes()
    strategies = {'default': zlib.Z_DEFAULT_STRATEGY, 'filtered': zlib.Z_FILTERED, 'huffman': zlib.Z_HUFFMAN_ONLY,
                  'rle': zlib.Z_RLE, 'fixed': zlib.Z_FIXED}
    for name, raw in samples.items():
        big = len(raw) > 200000
        for level in ((0, 1, 6, 9) if big else range(10)):
            for sname, strategy in strategies.items():
                if big and sname not in ('default', 'fixed'):
                    continue
                for mode in ('raw', 'zlib', 'gzip'):
                    if big and mode != 'gzip' and level != 6:
                        continue
                    c = zlib.compressobj(level, zlib.DEFLATED, WBITS[mode], 9 if level % 2 else 8, strategy)
                    data = c.compress(raw) + c.flush()
                    run.add('s2-blocks', f'{name} level {level} {sname}', mode, data, ok(raw))
        # one stream of many blocks: a full flush every few kilobytes
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        data = b''.join(c.compress(raw[i:i + 3000]) + c.flush(zlib.Z_FULL_FLUSH) for i in range(0, min(len(raw), 60000), 3000)) + c.flush()
        run.add('s2-blocks', f'{name} flushed', 'raw', data, ok(raw[:min(len(raw), 60000)]))
    parts = [samples['dickens'][:5000], b'', samples['random'][:3000]]
    members = b''
    for i, p in enumerate(parts):
        c = zlib.compressobj(6, zlib.DEFLATED, 31)
        members += c.compress(p) + c.flush() + (bytes(7) if i == 0 else b'')
    run.add('s2-blocks', 'three gzip members, padded', 'gzip', members, ok(b''.join(parts)))
    run.add('s2-blocks', 'gzip member then zeros', 'gzip', members + bytes(16), ok(b''.join(parts)))


def small_streams(corpus):
    """Small streams in each framing, for s3 and s4."""
    text = (Path(corpus) / 'xml').read_bytes()
    rng = random.Random(1952)
    raws = {'text 2k': text[:2000], 'text 300': text[5000:5300], 'random 600': rng.randbytes(600),
            'runs 3k': bytes(1000) + b'ab' * 700 + text[9000:9600]}
    out = []
    for name, raw in raws.items():
        for mode in ('raw', 'zlib', 'gzip'):
            for level, strategy in ((6, zlib.Z_DEFAULT_STRATEGY), (1, zlib.Z_FIXED), (0, zlib.Z_DEFAULT_STRATEGY)):
                c = zlib.compressobj(level, zlib.DEFLATED, WBITS[mode], 8, strategy)
                out.append((f'{name} level {level} strategy {strategy}', mode, c.compress(raw) + c.flush()))
    return out


def truncated(run, streams):
    """s3: prefixes."""
    for name, mode, data in streams:
        cuts = range(len(data)) if len(data) <= 400 else sorted(set(range(40)) | set(range(len(data) - 40, len(data))) | set(random.Random(len(data)).sample(range(len(data)), 120)))
        for k in cuts:
            run.add('s3-truncated', f'{name} cut at {k}', mode, data[:k], expected(data[:k], mode))


def corrupt(run, streams):
    """s4: each byte changed."""
    rng = random.Random(1953)
    for name, mode, data in streams:
        positions = range(len(data)) if len(data) <= 300 else sorted(rng.sample(range(len(data)), 300))
        for p in positions:
            b = bytearray(data)
            b[p] ^= rng.randrange(1, 256)
            b = bytes(b)
            run.add('s4-corrupt', f'{name} byte {p}', mode, b, expected(b, mode))


def limit(run):
    """s5: the output cap."""
    for mode in ('raw', 'zlib', 'gzip'):
        for n, want in ((CAP, ok(bytes(CAP))), (CAP + 1, ('limit',)), (64 << 20, ('limit',))):
            c = zlib.compressobj(9, zlib.DEFLATED, WBITS[mode])
            run.add('s5-limit', f'{n} zeros', f'{mode}-cap', c.compress(bytes(n)) + c.flush(), want)
        c = zlib.compressobj(9, zlib.DEFLATED, WBITS[mode])
        bomb = c.compress(bytes(64 << 20)) + c.flush()
        run.add('s5-limit', '64 MiB without a cap', mode, bomb, ok(bytes(64 << 20)))


def dictionary(run, corpus):
    """s6: preset dictionaries."""
    text = (Path(corpus) / 'xml').read_bytes()
    zdict, raw = text[:32768], text[32768:50000]
    c = zlib.compressobj(6, zlib.DEFLATED, 15, 8, zlib.Z_DEFAULT_STRATEGY, zdict)
    data = c.compress(raw) + c.flush()
    for key, d in (('right', zdict), ('wrong', text[1:32769])):
        path = run.work / f'dict-{key}.bin'
        path.write_bytes(d)
        run.dicts[f'zlib-dict:{key}'] = path
    run.add('s6-dictionary', 'with its dictionary', 'zlib-dict:right', data, ok(raw))
    run.add('s6-dictionary', 'with another dictionary', 'zlib-dict:wrong', data, ('refused', 'incorrect data check'))
    run.add('s6-dictionary', 'with none', 'zlib', data, ('need dictionary',))


def matched(before, length, dist):
    """A raw stream: `before` stored, then one match in a fixed-code block."""
    bits = []

    def low(v, n):  # as DEFLATE packs a number
        bits.extend(v >> i & 1 for i in range(n))

    def code(v, n):  # as it packs a Huffman code
        bits.extend(v >> n - 1 - i & 1 for i in range(n))

    out = b''.join(b'\0' + struct.pack('<HH', len(c), len(c) ^ 65535) + c for c in (before[i:i + 65535] for i in range(0, len(before), 65535)))
    low(1, 1)
    low(1, 2)
    sym, extra, base = 285, 0, 258
    if length < 258:
        extra = max(0, (length - 3).bit_length() - 3)
        sym, base = 257 + 4 * extra + (length - 3 >> extra), 3 + (length - 3 >> extra << extra)
    code(sym - 256, 7) if sym < 280 else code(192 + sym - 280, 8)
    low(length - base, extra)
    d = dist - 1
    extra = max(0, d.bit_length() - 2)
    code(2 * extra + (d >> extra), 5)
    low(d & (1 << extra) - 1, extra)
    code(0, 7)
    low(0, -len(bits) % 8)
    return out + bytes(sum(b << i for i, b in enumerate(bits[k:k + 8])) for k in range(0, len(bits), 8))


def distances(run):
    """s9."""
    before = random.Random(8).randbytes(32768)
    ends = {1, 2, 3, 4} | {(2 + k << e) + 1 + top for e in range(1, 14) for k in range(2) for top in (0, (1 << e) - 1)}
    seen = set()
    for dist in sorted(ends):
        for length in (3, 7, 8, 9, 10, 11, 16, 17, 32, 33, 257, 258):
            for reach in (dist, dist - 1):
                data = matched(before[:reach], length, dist)
                want = expected(data, 'raw')
                seen.add((want[0], reach == dist))
                run.add('s9-distances', f'{length} bytes from {dist} back, after {reach}', 'raw', data, want)
    if seen != {('ok', True), ('refused', False)}:
        sys.exit(f'the hand-written matches are not what they should be: {seen}')


def large(run, corpus):
    """s7: inputs past the standard library's stack ceiling."""
    for name in ('dickens', 'mozilla', 'webster'):
        raw = (Path(corpus) / name).read_bytes()
        for mode in ('raw', 'zlib', 'gzip'):
            c = zlib.compressobj(6, zlib.DEFLATED, WBITS[mode])
            run.add('s7-large', f'{name} ({len(raw)} bytes)', mode, c.compress(raw) + c.flush(), ok(raw))


def bits(*fields):
    """A DEFLATE stream's bytes from (value, width) fields, each sent low bit first."""
    word = at = 0
    for value, width in fields:
        word |= value << at
        at += width
    return word.to_bytes((at + 7) // 8, 'little')


def gzip_header(flags, extra=b'extra field', name=b'a name', comment=b'a comment'):
    """A gzip member header with the optional fields `flags` names (RFC 1952 2.3)."""
    h = bytes([31, 139, 8, flags, 1, 2, 3, 4, 0, 255])
    if flags & 4:
        h += len(extra).to_bytes(2, 'little') + extra
    if flags & 8:
        h += name + b'\0'
    if flags & 16:
        h += comment + b'\0'
    if flags & 2:
        h += (zlib.crc32(h) & 65535).to_bytes(2, 'little')
    return h


def adler_edges():
    """Inputs whose Adler-32 sums, before reduction, land on 65521 or beside it."""
    for low in range(65519, 65524):
        full, rest = divmod(low - 1, 255)
        yield f'low sum {low}', b'\xff' * full + bytes([rest])
    for k in range(1, 400):  # the high sum after `n` zeros and a byte `v` is n + 1 + v
        n = 65521 * k - 1 - (k % 256)
        if k in (1, 2, 16) or k == 399:
            for v in (k % 256, k % 256 + 1, (k % 256) - 1):
                yield f'high sum {n + 1 + v}', bytes(n) + bytes([v])


def checks(run):
    """s8: one check of the decoder at a time."""
    s = 's8-checks'
    raw = b'the same few words, the same few words'
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    body = c.compress(raw) + c.flush()
    member = body + zlib.crc32(raw).to_bytes(4, 'little') + len(raw).to_bytes(4, 'little')
    for flags in range(32):
        data = gzip_header(flags) + member
        run.add(s, f'gzip header, flags {flags}', 'gzip', data, ok(raw))
        for k in range(len(gzip_header(flags)) + 1):
            run.add(s, f'gzip header, flags {flags}, cut at {k}', 'gzip', data[:k], expected(data[:k], 'gzip'))
    long = gzip_header(4, extra=bytes(range(256)) * 255) + member
    run.add(s, 'gzip header, extra field of 65280 bytes', 'gzip', long, ok(raw))

    trailer = zlib.adler32(raw).to_bytes(4, 'big')
    for window in range(16):
        cmf = window << 4 | 8
        data = bytes([cmf, -(cmf << 8) % 31]) + body + trailer
        run.add(s, f'zlib window field {window}', 'zlib', data, expected(data, 'zlib'))

    for hlit, hdist in ((29, 29), (30, 0), (31, 0), (0, 29), (0, 30), (0, 31)):
        data = bits((1, 1), (2, 2), (hlit, 5), (hdist, 5), (15, 4), (0, 400))
        run.add(s, f'{hlit + 257} length and {hdist + 1} distance symbols, no code lengths', 'raw', data, expected(data, 'raw'))
    for k in range(len(empty := bits((1, 1), (2, 2), (0, 5), (0, 5), (15, 4), (0, 400)))):
        run.add(s, f'no code lengths, cut at {k}', 'raw', empty[:k], expected(empty[:k], 'raw'))

    # lengths 1 and 1 for symbols 256 and 257, none for distances; the length code 257 ends byte 12
    lone = bits((1, 1), (2, 2), (1, 5), (0, 5), (14, 4), (0, 6), (1, 3), (2, 3), *[(0, 3)] * 13, (2, 3),
                (0, 1), (127, 7), (0, 1), (106, 7), (1, 2), (3, 2), (3, 2), (1, 2), (1, 1), (0, 24))
    for k in range(len(lone) + 1):
        run.add(s, f'a match with no distance code, cut at {k}', 'raw', lone[:k], expected(lone[:k], 'raw'))

    # `CAP` bytes and one more, then a block type no stream has
    fault = bytes([7])
    half = bytes([0]) + (CAP // 2 + 1).to_bytes(2, 'little') + (65535 - CAP // 2 - 1).to_bytes(2, 'little') + bytes(CAP // 2 + 1)
    run.add(s, 'stored past the cap, then a fault', 'raw-cap', half + half + fault, ('limit',))
    run.add(s, 'stored past the cap, then a fault, no cap', 'raw', half + half + fault, expected(half + half + fault, 'raw'))
    # the fixed code, its codes sent high bit first: a zero byte, matches of 258 at distance 1, symbol 286
    bomb = bits((1, 1), (1, 2), (0b00001100, 8), *[(0b10100011, 8), (0, 5)] * (CAP // 128), (0b01100011, 8), (0, 64))
    run.add(s, 'Huffman past the cap, then a fault', 'raw-cap', bomb, ('limit',))
    run.add(s, 'Huffman past the cap, then a fault, no cap', 'raw', bomb, expected(bomb, 'raw'))

    for name, data in adler_edges():
        run.add(s, f'Adler-32, {name}', 'zlib', zlib.compress(data), ok(data))


def main():
    cli, cover, corpus, work = sys.argv[1:5]
    result = sys.argv[sys.argv.index('--result') + 1] if '--result' in sys.argv else None
    run = Run(cli, work, agrees)

    tries, infs = infcover(cover)
    for data, name, err in tries:
        if err == 1:
            run.add('s1-infcover', f'try {name}', 'raw', data, ('refused', name))
        elif err == -1:
            run.add('s1-infcover', f'try {name}', 'auto', data, ('refused', name))
        else:
            run.add('s1-infcover', f'try {name}', 'raw', data, expected(data, 'raw'))
    for data, name, win in infs:
        mode = 'raw' if win < 0 else 'gzip' if win == 31 else 'auto' if win == 47 else 'zlib' if win in (0, 8, 9, 10, 11, 12, 13, 14, 15) else None
        if mode is not None:
            run.add('s1-infcover', f'inf {name} (window {win})', mode, data, expected(data, mode))

    blocks(run, corpus)
    streams = small_streams(corpus)
    truncated(run, streams)
    corrupt(run, streams)
    limit(run)
    dictionary(run, corpus)
    large(run, corpus)
    checks(run)
    distances(run)

    run.finish(f"zlib {zlib.ZLIB_RUNTIME_VERSION}, through Python's zlib module", result)


if __name__ == '__main__':
    main()
