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

Prints each section's count and its failures (the first 20 of each), then a summary line, and
writes `{suite, passed, total, date}` to PATH for the registry's tally (cinch-ports README, "The
registry"), with the sections beside; exits 1 when any case fails.
"""

import datetime as dt
import json
import random
import re
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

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


def ok(raw):
    return ('ok', len(raw), zlib.crc32(raw))


def parse(line):
    if line.startswith('ok '):
        _, n, c = line.split()
        return ('ok', int(n), int(c))
    if line.startswith('refused '):
        return ('refused', line[len('refused '):])
    return (line,)


def agrees(got, want):
    if want == ('refused', None):
        return got[0] in ('refused', 'truncated')
    return got == want


BATCH_FILES = 500
BATCH_BYTES = 32 << 20


def batches(items):
    """`items` (index, path) split into calls of the CLI of at most BATCH_FILES files and about
    BATCH_BYTES of compressed input, so the memory one process holds stays bounded."""
    batch, size = [], 0
    for item in items:
        n = item[1].stat().st_size
        if batch and (len(batch) >= BATCH_FILES or size + n > BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += n
    if batch:
        yield batch


class Run:
    """The cases of one run, written under WORK and read by CLI a mode at a time."""

    def __init__(self, cli, work):
        self.cli, self.work = cli, Path(work)
        self.cases = []  # (section, name, mode, path, expected)
        self.dicts = {}

    def add(self, section, name, mode, data, want):
        path = self.work / section / f'{len(self.cases):06d}.bin'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.cases.append((section, name, mode, path, want))

    def judge(self):
        """Run CLI over every case; per section, the count and the failures."""
        got = {}
        groups = {}
        for i, (_s, _n, mode, path, _w) in enumerate(self.cases):
            groups.setdefault(mode, []).append((i, path))
        for mode, items in groups.items():
            args = [self.cli, mode.split(':')[0]]
            if mode.startswith('zlib-dict:'):
                args.append(str(self.dicts[mode]))
            for batch in batches(items):
                r = subprocess.run([*args, *(str(p) for _, p in batch)], capture_output=True, text=True, check=False)  # noqa: S603 -- our own program
                lines = r.stdout.splitlines()
                if r.returncode != 0 or len(lines) != len(batch):
                    sys.exit(f'{mode}: cli exited {r.returncode} with {len(lines)} lines for {len(batch)} files\n{r.stderr[-2000:]}')
                for (i, _), line in zip(batch, lines, strict=True):
                    got[i] = parse(line)
        sections = {}
        for i, (s, name, mode, path, want) in enumerate(self.cases):
            count, fails = sections.setdefault(s, [0, []])
            sections[s][0] = count + 1
            if not agrees(got[i], want):
                fails.append(f'{name} [{mode}] {path.name}: expected {want}, got {got[i]}')
        return sections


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


def large(run, corpus):
    """s7: inputs past the standard library's stack ceiling."""
    for name in ('dickens', 'mozilla', 'webster'):
        raw = (Path(corpus) / name).read_bytes()
        for mode in ('raw', 'zlib', 'gzip'):
            c = zlib.compressobj(6, zlib.DEFLATED, WBITS[mode])
            run.add('s7-large', f'{name} ({len(raw)} bytes)', mode, c.compress(raw) + c.flush(), ok(raw))


def main():
    cli, cover, corpus, work = sys.argv[1:5]
    result = sys.argv[sys.argv.index('--result') + 1] if '--result' in sys.argv else None
    work = Path(work)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    (work / 'CACHEDIR.TAG').write_text('Signature: 8a477f597d28d172789f06886806bc55\n# deflate/conformance.py: streams for one run, replaced by the next.\n')
    (work / '.gitignore').write_text('*\n')
    run = Run(cli, work)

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

    sections = run.judge()
    failed = 0
    summary = {}
    for s in sorted(sections):
        count, fails = sections[s]
        failed += len(fails)
        summary[s] = {'cases': count, 'failed': len(fails)}
        print(f'{s}: {count} cases, {len(fails)} failed', flush=True)
        for f in fails[:20]:
            print(f'  {f}')
    print('summary ' + json.dumps(summary))
    if result:
        total = sum(v['cases'] for v in summary.values())
        Path(result).write_text(json.dumps({'suite': 'deflate', 'passed': total - failed, 'total': total,
                                            'date': dt.datetime.now(dt.UTC).strftime('%Y-%m-%d'),
                                            'sections': summary}, indent=1) + '\n')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
