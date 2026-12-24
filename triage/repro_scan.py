"""Shrink the two standard-library faults for upstream reports, with no harness but the
programs (triage/repro-zstd.cinch, triage/repro-zlib.cinch) and Python.

    python3 -I triage/repro_scan.py zstd REPRO_ZSTD XML WORK
    python3 -I triage/repro_scan.py zlib REPRO_ZLIB WORK

zstd: windows of Silesia xml, every 256 KiB of offset, lengths rising from 128 KiB in 4 KiB
steps, each compressed by REPRO_ZSTD and judged by `zstd -t`; the first window refused is cut
from both ends a step at a time while still refused. Prints the window's offset and length
and leaves it as WORK/zstd-min.bin.

zlib: generated text (numbered lines, so it is not a single repeat), N MiB compressed by
Python's zlib at level 6, read by REPRO_ZLIB; N doubles until the program dies, then is
bisected to 64 KiB. Prints the largest size that decodes and the smallest that does not, with
the exit status and message, and leaves the smallest as WORK/zlib-min.z with the generator.
"""

import subprocess
import sys
import zlib
from pathlib import Path


def zstd_refused(prog, data, work):
    inp, out = work / 'zin.bin', work / 'zin.zst'
    inp.write_bytes(data)
    subprocess.run([prog, str(inp), str(out)], check=True)  # noqa: S603
    return subprocess.run(['zstd', '-t', '-q', str(out)], capture_output=True, check=False).returncode != 0  # noqa: S603, S607


def scan_zstd(prog, xml, work):
    x = Path(xml).read_bytes()
    found = None
    for length in range(128 * 1024 + 1, 400 * 1024, 4096):
        for off in range(0, len(x) - length, 256 * 1024):
            if zstd_refused(prog, x[off:off + length], work):
                found = (off, length)
                break
        if found:
            break
    if not found:
        print('zstd: no window up to 400 KiB refused')
        return
    off, length = found
    print(f'zstd: first refused window: offset {off}, length {length}', flush=True)
    for side in ('end', 'start'):
        step = 2048
        while step >= 1:
            o2, l2 = (off, length - step) if side == 'end' else (off + step, length - step)
            if zstd_refused(prog, x[o2:o2 + l2], work):
                off, length = o2, l2
            else:
                step //= 2
    (work / 'zstd-min.bin').write_bytes(x[off:off + length])
    print(f'zstd: smallest refused: xml[{off}:{off + length}], {length} bytes')


def text(mib):
    """`mib` MiB of numbered lines."""
    line = b'%08d the quick brown fox jumps over the lazy dog, again and again\n'
    n = mib * 1024 * 1024 // len(line % 0) + 1
    return b''.join(line % i for i in range(n))[:mib * 1024 * 1024]


def zlib_run(prog, size, work):
    """(decoded ok, exit, output) for `size` bytes of text."""
    data = text(1 + size // (1024 * 1024))[:size]
    path = work / 'zin.z'
    path.write_bytes(zlib.compress(data, 6))
    r = subprocess.run([prog, str(path)], capture_output=True, text=True, check=False)  # noqa: S603
    return r.returncode == 0 and r.stdout.strip() == str(size), r.returncode, (r.stdout + r.stderr).strip()[-200:]


def scan_zlib(prog, work):
    good, size = 0, 1024 * 1024
    while True:
        ok, code, out = zlib_run(prog, size, work)
        print(f'zlib: {size} bytes: exit {code}, {out}', flush=True)
        if not ok:
            break
        good, size = size, size * 2
        if size > 512 * 1024 * 1024:
            print('zlib: decodes up to 512 MiB')
            return
    bad = size
    while bad - good > 64 * 1024:
        mid = (good + bad) // 2
        if zlib_run(prog, mid, work)[0]:
            good = mid
        else:
            bad = mid
    ok, code, out = zlib_run(prog, bad, work)
    print(f'zlib: decodes {good} bytes; fails at {bad} bytes (exit {code}: {out})')
    print(f'zlib: compressed sizes: {len(zlib.compress(text(1 + good // 1048576)[:good], 6))} and {(work / "zin.z").stat().st_size}')
    (work / 'zin.z').rename(work / 'zlib-min.z')


def main():
    kind = sys.argv[1]
    work = Path(sys.argv[-1])
    work.mkdir(parents=True, exist_ok=True)
    if kind == 'zstd':
        scan_zstd(sys.argv[2], sys.argv[3], work)
    else:
        scan_zlib(sys.argv[2], work)


if __name__ == '__main__':
    main()
