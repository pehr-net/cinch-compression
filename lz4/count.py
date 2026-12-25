#!/usr/bin/env python3
"""The instructions one LZ4 block call takes, by callgrind (steps/lz4-count.sh).

Usage: count.py CINCH FLEX LIBLZ4 LIBLZ4_SO CORPUS WORK

Each program takes MODE TIMES FILE and is run once and twice, so the difference is one call
without the start, the read or the print. Every program must print the same length for a block
it decompresses. Prints a row a file and mode: instructions per byte of plain data, and ours over
each other's.
"""

import ctypes
import re
import subprocess
import sys
from pathlib import Path

FILES = ('dickens', 'xml', 'x-ray', 'ooffice', 'sao')


def record(lib, raw):
    """`raw`'s size in eight bytes and then its block, compressed by liblz4."""
    room = lib.LZ4_compressBound(len(raw))
    out = ctypes.create_string_buffer(room)
    n = lib.LZ4_compress_default(raw, out, len(raw), room)
    if n <= 0:
        sys.exit('liblz4 did not compress')
    return len(raw).to_bytes(8, 'little') + out.raw[:n]


def collected(program, mode, times, path):
    """(instructions, what it printed)."""
    cmd = ['valgrind', '--tool=callgrind', '--callgrind-out-file=/dev/null', program, mode, str(times), str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)  # noqa: S603 -- our own programs
    found = re.search(r'Collected : (\d+)', r.stderr)
    if r.returncode or not found:
        sys.exit(f'{program} {mode} {path}: exit {r.returncode}\n{r.stderr[-2000:]}')
    return int(found[1]), r.stdout.strip()


def one_call(job):
    program, mode, path = job
    once, _ = collected(program, mode, 1, path)
    twice, said = collected(program, mode, 2, path)
    return twice - once, said


def main():
    cinch, flex, c, so, corpus, work = sys.argv[1:]
    lib = ctypes.CDLL(so)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    jobs = []
    for name in FILES:
        raw = Path(corpus, name)
        packed = work / f'{name}.block'
        packed.write_bytes(record(lib, raw.read_bytes()))
        jobs += [(p, mode, path) for mode, path in (('decompress', packed), ('compress', raw)) for p in (cinch, flex, c)]
    got = [one_call(job) for job in jobs]
    print(f'{"file":10}{"mode":12}{"ours/B":>8}{"flex/B":>8}{"C/B":>8}{"ours/flex":>11}{"ours/C":>8}')
    for i in range(0, len(jobs), 3):
        _, mode, path = jobs[i]
        size = Path(corpus, path.stem).stat().st_size
        (ours, a), (theirs, b), (ref, z) = got[i:i + 3]
        if mode == 'decompress' and not a == b == z == str(size):
            sys.exit(f'{path.name}: lengths {a}, {b}, {z}, expected {size}')
        if mode == 'compress' and a != b:
            sys.exit(f'{path.name}: compressed lengths {a} and {b}')
        print(f'{path.stem:10}{mode:12}{ours / size:8.2f}{theirs / size:8.2f}{ref / size:8.2f}{ours / theirs:11.2f}{ours / ref:8.2f}')


if __name__ == '__main__':
    main()
