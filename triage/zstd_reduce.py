"""Reduce a Zstandard round trip that libzstd refuses to the smallest input that shows it.

    python3 -I triage/zstd_reduce.py FRAME_PROGRAM FILE LEVEL WORK

FRAME_PROGRAM is triage/zstd-frame.cinch built. Each candidate input is written under WORK,
compressed by Cinch's standard library at LEVEL, and the frame judged three ways: `zstd -t`
(libzstd's own checker), Python's compression.zstd decompressing it to the input, and the
standard library's own decoder (the program's `self` line). The input is cut first by halving
its length while the failure holds, then by trimming its start, then its end, a step at a
time. Prints each judgement of the final input, its size, and leaves it as WORK/min.bin with
the frame as WORK/min.zst.
"""

import subprocess
import sys
from compression import zstd
from pathlib import Path


def judge(prog, level, data, work):
    """(libzstd's verdict, Python's, Cinch's own) on Cinch's frame of `data`."""
    inp, out = work / 'in.bin', work / 'in.zst'
    inp.write_bytes(data)
    r = subprocess.run([prog, str(level), str(inp), str(out)], capture_output=True, text=True, check=False)  # noqa: S603
    if r.returncode != 0:
        sys.exit(f'zstd-frame exited {r.returncode}: {r.stderr[-500:]}')
    t = subprocess.run(['zstd', '-t', '-q', str(out)], capture_output=True, text=True, check=False)  # noqa: S603, S607
    libzstd = 'ok' if t.returncode == 0 else 'refused: ' + t.stderr.strip().splitlines()[-1]
    try:
        py = 'ok' if zstd.decompress(out.read_bytes()) == data else 'different output'
    except zstd.ZstdError as e:
        py = f'refused: {e}'
    return libzstd, py, r.stdout.strip()


def fails(v):
    return v[0] != 'ok' or v[1] != 'ok'


def main():
    prog, path, level, work = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4])
    work.mkdir(parents=True, exist_ok=True)
    data = path.read_bytes()
    v = judge(prog, level, data, work)
    print(f'whole {path.name} ({len(data)} bytes) level {level}: libzstd {v[0]}; python {v[1]}; {v[2]}', flush=True)
    if not fails(v):
        return
    while len(data) > 1:
        half = data[:len(data) // 2]
        if not fails(judge(prog, level, half, work)):
            break
        data = half
    for side in ('start', 'end'):
        step = max(1, len(data) // 16)
        while step >= 1:
            cut = data[step:] if side == 'start' else data[:-step]
            if cut and fails(judge(prog, level, cut, work)):
                data = cut
            else:
                step //= 2
    v = judge(prog, level, data, work)
    (work / 'min.bin').write_bytes(data)
    (work / 'min.zst').write_bytes((work / 'in.zst').read_bytes())
    print(f'smallest: {len(data)} bytes, frame {len(Path(work / "min.zst").read_bytes())} bytes; libzstd {v[0]}; python {v[1]}; {v[2]}')
    print('input head: ' + data[:120].hex())


if __name__ == '__main__':
    main()
