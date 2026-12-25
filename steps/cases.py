"""The cases of a codec's conformance run: streams written out, read by the codec's CLI in
batches, and its verdicts compared with the reference's (deflate/conformance.py,
zstd/conformance.py).
"""

import datetime as dt
import json
import operator
import os
import shutil
import subprocess
import sys
import zlib
from pathlib import Path


def ok(raw):
    return ('ok', len(raw), zlib.crc32(raw))


def parse(line):
    if line.startswith('ok '):
        _, n, c = line.split()
        return ('ok', int(n), int(c))
    if line.startswith('refused '):
        return ('refused', line[len('refused '):])
    return (line,)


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
    """The cases of one run, written under WORK and read by CLI a mode at a time.

    A case is a section, a name, the mode CLI reads it in, the stream and the verdict expected.
    A mode `NAME:KEY` is CLI's mode NAME with the dictionary file `dicts` holds for it, given
    first; where `memory` holds a number of bytes for it, CLI reads its files one at a time with
    no more address space than that, and a run that fails is that case's verdict. `stacks` does the
    same with a stack size, as Cinch's runtime reads it (CINCH_STACK_SIZE, such as `2M`). `agrees`
    compares CLI's verdict with the expected one.
    """

    def __init__(self, cli, work, agrees=operator.eq):
        self.cli, self.work, self.agrees = cli, Path(work), agrees
        if self.work.exists():
            shutil.rmtree(self.work)
        self.work.mkdir(parents=True)
        (self.work / 'CACHEDIR.TAG').write_text('Signature: 8a477f597d28d172789f06886806bc55\n# steps/cases.py: streams for one conformance run, replaced by the next.\n')
        (self.work / '.gitignore').write_text('*\n')
        self.cases = []  # (section, name, mode, path, expected)
        self.dicts = {}
        self.memory = {}
        self.stacks = {}

    def add(self, section, name, mode, data, want):
        path = self.work / section / f'{len(self.cases):06d}.bin'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.cases.append((section, name, mode, path, want))

    def space(self, mode, data):
        """The least address space, in bytes and to a MiB, in which CLI reads `data` in `mode`. Cinch's
        runtime reserves its threads' stacks before the program starts, over a GiB of it."""
        path = self.work / 'space.bin'
        path.write_bytes(data)
        low, high = 0, 1 << 16
        while high - low > 1:
            at = (low + high) // 2
            r = subprocess.run(['prlimit', f'--as={at << 20}', self.cli, mode, str(path)], capture_output=True, check=False, timeout=60)  # noqa: S603, S607 -- our own program
            low, high = (low, at) if r.returncode == 0 else (at, high)
        if high == 1 << 16:
            sys.exit(f'{mode}: cli reads a small file in no address space up to 64 GiB')
        return high << 20

    def read(self, mode, items):
        """CLI's verdict on each of `items` (index, path), read in `mode`: (index, verdict)."""
        args = [self.cli, mode.split(':')[0]]
        if mode in self.dicts:
            args.append(str(self.dicts[mode]))
        held, stack = self.memory.get(mode), self.stacks.get(mode)
        if held:
            args = ['prlimit', f'--as={held}', *args]
        env = {**os.environ, 'CINCH_STACK_SIZE': stack} if stack else None
        bounds = [*([f'{held} bytes of address space'] if held else []), *([f'a stack of {stack}'] if stack else [])]
        for batch in ([item] for item in items) if bounds else batches(items):
            r = subprocess.run([*args, *(str(p) for _, p in batch)], capture_output=True, text=True, check=False, timeout=300, env=env)  # noqa: S603 -- our own program
            lines = r.stdout.splitlines()
            if bounds and r.returncode:
                yield batch[0][0], (f'exited {r.returncode} with {" and ".join(bounds)}',)
                continue
            if r.returncode != 0 or len(lines) != len(batch):
                sys.exit(f'{mode}: cli exited {r.returncode} with {len(lines)} lines for {len(batch)} files\n{r.stderr[-2000:]}')
            yield from ((i, parse(line)) for (i, _), line in zip(batch, lines, strict=True))

    def judge(self):
        """Run CLI over every case; per section, the count and the failures."""
        got = {}
        groups = {}
        for i, (_s, _n, mode, path, _w) in enumerate(self.cases):
            groups.setdefault(mode, []).append((i, path))
        print(f'{len(self.cases)} cases written', flush=True)
        for mode, items in groups.items():
            got.update(self.read(mode, items))
        sections = {}
        for i, (s, name, mode, path, want) in enumerate(self.cases):
            count, fails = sections.setdefault(s, [0, []])
            sections[s][0] = count + 1
            if not self.agrees(got[i], want):
                fails.append(f'{name} [{mode}] {path.name}: expected {want}, got {got[i]}')
        return sections

    def finish(self, suite, result=None):
        """Judge, print each section's count and first failures, write the counts to `result`
        for the registry (cinch-ports README, "The registry") under `suite`, which says who judged
        the codec, with the commit the kit shipped ($PORT_COMMIT, `-dirty` where the tree differed
        from it), and exit 1 on any failure."""
        sections = self.judge()
        failed = 0
        summary = {}
        for s in sorted(sections):
            count, fails = sections[s]
            failed += len(fails)
            summary[s] = {'passed': count - len(fails), 'total': count}
            print(f'{s}: {count} cases, {len(fails)} failed', flush=True)
            for f in fails[:20]:
                print(f'  {f}')
        print('summary ' + json.dumps(summary))
        if result:
            total = sum(v['total'] for v in summary.values())
            commit = os.environ.get('PORT_COMMIT')
            Path(result).write_text(json.dumps({'suite': suite, 'passed': total - failed, 'total': total,
                                                'date': dt.datetime.now(dt.UTC).strftime('%Y-%m-%d'),
                                                **({'port_commit': commit} if commit else {}),
                                                'sections': summary}, indent=1) + '\n')
        sys.exit(1 if failed else 0)
