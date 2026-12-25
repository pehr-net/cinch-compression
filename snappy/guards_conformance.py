"""The conformance cases, small and malformed, over Snappy with one guard removed at a time.

    python3 -I snappy/guards_conformance.py EDITS TESTDATA OUT [PART]

EDITS lists removals Stage 3 accepted from the kit's guards step (`guards --claim
snappy:parser/bounds`), each a file, a place in its text and what is put there. A program with
one of them still proves its claim, so only a test can tell it from the original.
snappy/mistakes.json is such a list written by hand, the mistakes the compressor could make, each
placed by its text alone, which must occur once; one that `not built` is refused by the proofs.
This builds
snappy/cli.cinch with each (--opt 0) and runs snappy/conformance.py's cases over it, both formats
and both directions, the corpus replaced by this repository's own text cut to 300 kB.

Per removal: the sections that fail, `broke` (crashed, or stopped past LIMIT seconds or MEMORY),
or `passes everything`: a check a later one repeats, a choice between two right routes, or a
missing test. The compressed size is compared too: a removal that only makes our output larger is
`same bytes back, other size`. The unedited program goes first and must pass.
PART, as 2/4, takes that share of the list, so a long run can be split; each version's result is
printed with its seconds as it ends.
"""

import json
import os
import random
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'steps')]
import conformance as c  # noqa: E402 -- beside this file, which -I leaves off the path
from cases import Run, batches, parse  # noqa: E402

LIMIT = 60
MEMORY = 3 << 30


def corpus(at):
    """The files conformance.py reads by name, made from this repository."""
    at.mkdir(parents=True)
    text = b''.join(p.read_bytes() for d in ('deflate', 'snappy', 'proofs') for p in sorted((HERE.parent / d).glob('*.cinch')))
    text = (text * 4)[:300000]
    (at / 'xml').write_bytes(text)
    (at / 'dickens').write_bytes(text[::-1])
    (at / 'x-ray').write_bytes(bytes(b >> 3 for b in random.Random(7).randbytes(300000)))
    return at


def bounded():
    resource.setrlimit(resource.RLIMIT_DATA, (MEMORY, MEMORY))


def call(args, paths):
    return subprocess.run([*args, *(str(p) for p in paths)], capture_output=True, text=True, check=False,  # noqa: S603 -- our own program
                          timeout=LIMIT, preexec_fn=bounded)


def reads(run, cli, fails, broke):
    groups = {}
    for case in run.cases:
        groups.setdefault(case[2], []).append(case)
    for mode, group in groups.items():
        for batch in batches([(case, case[3]) for case in group]):
            try:
                r = call([cli, mode], [p for _, p in batch])
            except subprocess.TimeoutExpired:
                broke.add(f'stopped, {mode}')
                continue
            lines = r.stdout.splitlines()
            if r.returncode != 0 or len(lines) != len(batch):
                broke.add(f'crashed, {mode}: exit {r.returncode}')
            for (case, _), line in zip(batch, lines, strict=False):
                got = parse(line)
                if not c.agrees(got, case[4]):
                    n, first = fails.get(case[0], (0, f'{case[1]} [{mode}]: expected {case[4]}, got {got}'))
                    fails[case[0]] = (n + 1, first)


def writes(inputs, cli, work, fails, broke):
    """What the program compresses `inputs` to, read by libsnappy; the bytes it took, per mode."""
    sizes = {}
    for section, mode, read in (('c1-blocks', 'to-block', c.snappy.uncompress), ('c2-frames', 'to-frame', c.unframe)):
        folder = work / section
        folder.mkdir()
        paths = []
        for i, (_, raw) in enumerate(inputs):
            paths.append(folder / f'{i:06d}')
            paths[-1].write_bytes(raw)
        for batch in batches(list(enumerate(paths))):
            try:
                r = call([cli, mode], [p for _, p in batch])
                if r.returncode != 0:
                    broke.add(f'crashed, {mode}: exit {r.returncode}')
            except subprocess.TimeoutExpired:
                broke.add(f'stopped, {mode}')
        for (name, raw), path in zip(inputs, paths, strict=True):
            made = Path(f'{path}.sz')
            z = made.read_bytes() if made.exists() else b''
            sizes[mode] = sizes.get(mode, 0) + len(z)
            try:
                bad = made.exists() and (read(z) != raw or (mode == 'to-block' and len(z) > c.bound(len(raw))))
            except c.REFUSALS:
                bad = True
            if bad or not made.exists():
                n, first = fails.get(section, (0, name))
                fails[section] = (n + 1, first)
    return sizes


def one(shared, work, e):
    run, inputs, _ = shared
    tree = Path(tempfile.mkdtemp(dir=work))
    try:
        for d in ('snappy', 'common', 'deflate'):
            shutil.copytree(HERE.parent / d, tree / d, ignore=shutil.ignore_patterns('__pycache__'))
        if e:
            path = tree / e['file']
            text = path.read_text()
            start, end = e['at'] if 'at' in e else (text.find(e['held']), text.find(e['held']) + len(e['held']))
            if 'at' not in e and text.count(e['held']) != 1:
                return {'result': 'not placed'}
            if text[start:end] != e['held']:
                return {'result': 'not placed'}
            path.write_text(text[:start] + e['put'] + text[end:])
        r = subprocess.run([os.environ['CINCH_PROJECT'], '--stage', os.environ['CINCH_STAGE3'], '--root', '.', '--out', 'out',  # noqa: S603 -- the runner names the compiler
                            '--opt', '0', 'snappy/cli.cinch'], cwd=tree, capture_output=True, text=True, check=False,
                           env=dict(os.environ, CINCH_SHARED_CACHE=os.environ['CINCH_STAGE3_CACHE']))
        if r.returncode != 0:
            return {'result': 'not built', 'said': (r.stdout + r.stderr)[-600:]}
        fails, broke, cli = {}, set(), str(tree / 'out' / 'cli')
        reads(run, cli, fails, broke)
        sizes = writes(inputs, cli, tree, fails, broke)
        result = 'fails' if fails or broke else 'passes everything' if shared[2] in (None, sizes) else 'same bytes back, other size'
        return {'result': result, 'sections': fails, 'broke': sorted(broke), 'sizes': sizes}
    finally:
        shutil.rmtree(tree)


def main():
    edits = json.loads(Path(sys.argv[1]).read_text())
    part, parts = map(int, sys.argv[4].split('/')) if len(sys.argv) > 4 else (1, 1)
    edits = edits[part - 1::parts]
    c.lend_checksum()
    work = Path(tempfile.mkdtemp(prefix='snappy-guards-'))
    small = corpus(work / 'corpus')
    run = Run(None, work / 'cases', c.agrees)
    c.block_cases(run, sys.argv[2], small, random.Random(1))
    c.frame_cases(run, small, random.Random(2))
    inputs = [*c.samples(random.Random(3), small), *c.edges(random.Random(4)), *((p.name, p.read_bytes()) for p in sorted(small.iterdir()))]
    print(f'{len(run.cases)} cases to read, {2 * len(inputs)} to write; {len(edits)} removals', flush=True)
    whole = one((run, inputs, None), work, None)
    print('unedited:', json.dumps(whole), flush=True)
    if whole['result'] != 'passes everything':
        sys.exit(1)
    done = []

    for e in edits:
        began = time.monotonic()
        r = {k: e.get(k) for k in ('file', 'line', 'kind', 'guard')} | one((run, inputs, whole['sizes']), work, e)
        r['seconds'] = round(time.monotonic() - began, 1)
        done.append(r)
        print(f"{r['seconds']:6} s {r['result']:28} {r['file']}:{r['line']} {r['kind']} {r['guard']}  "
              f"{' '.join(f'{s}={n}' for s, (n, _) in r.get('sections', {}).items())} {'; '.join(r.get('broke', []))[:120]}", flush=True)
        Path(sys.argv[3]).write_text(json.dumps({'cases': len(run.cases), 'written': 2 * len(inputs), 'unedited': whole, 'removals': done}, indent=1) + '\n')
    shutil.rmtree(work)
    print({k: sum(r['result'] == k for r in done) for k in sorted({r['result'] for r in done})})


if __name__ == '__main__':
    main()
