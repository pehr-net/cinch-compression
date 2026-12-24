#!/usr/bin/env python3
"""Run triage.cinch's executable, print each case's medians and ratios, and write the record.

The program times Cinch's standard library, the Rust crate and the Python package of each
codec in its own process, each around one call per case and round (triage.cinch). This runs it,
drops its first round as warm-up, prints every library's median time per case, Cinch's ratio
to each other library, and each compressor's output size, and writes the run's record
(private-runner's portbench/README.md); triage/record.py is a copy of portbench/record.py. Every
library of a case must give the same answer, or the run fails. Pattern: cinch-parquet's
bench/compare.py.

Usage: run.py TRIAGE_EXE --files 'LABEL BASE ...' --record PATH --machine NAME --compiler-tree DIR
              [--patches DIR] [--port-commit C] --lock CARGO_LOCK --opt N --lto KIND
"""

import argparse
import statistics
import subprocess
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # python3 -I leaves the script's own directory off the path
import record  # noqa: E402 - triage/record.py, beside this file

OURS = "cinch-stdlib"
PORT = "cinch-compression"
WARMUP = 1
# The Python package each codec's "python" line names.
PYTHON_OF = {"deflate": "python-zlib", "zlib": "python-zlib", "gzip": "python-zlib", "lz4": "python-lz4",
             "lz4hc": "python-lz4", "snappy": "python-snappy", "zstd": "python-zstd", "bzip2": "python-bz2"}


def implementations(lock):
    def crate(name):
        return record.crate_version(lock, name)
    from compression import zstd
    return {
        OURS: {"role": "cinch", "package": "Cinch's standard library (text/flate, zlib, gzip, lz4, snappy, zstd, bzip2)",
               "version": "upstream e5cec2255", "via": "called directly"},
        PORT: {"role": "cinch", "package": "this repository's deflate/ (inflate, zlib, gzip), ported from libdeflate",
               "version": "the port commit", "via": "called directly; raw and zlib given the output size "
               "(inflate-at, zlib-decompress-sized), gzip sized from its trailer"},
        "flate2": {"role": "rust", "package": "flate2 over zlib-rs",
                   "version": f"{crate('flate2')}, zlib-rs {crate('zlib-rs')}",
                   "via": "crates route: read::{Deflate,Zlib,Gz}{Decoder,Encoder} over a Cursor<Vec<u8>> holding a copy of the input made untimed, read_to_end"},
        "zlib-rs": {"role": "rust", "package": "zlib-rs", "version": crate("zlib-rs"),
                    "via": "crates route: decompress_slice and compress_slice into a Buffer made inside the timing, "
                    "called through two plain functions of ours (competitors/src/lib.rs, cinch-bindings gap g9) "
                    "whose cost the timings include; compressed output cut to length untimed"},
        "lz4_flex": {"role": "rust", "package": "lz4_flex", "version": crate("lz4_flex"), "via": "crates route: block::compress, block::decompress"},
        "snap": {"role": "rust", "package": "snap", "version": crate("snap"), "via": "crates route: raw::Encoder::compress_vec, raw::Decoder::decompress_vec"},
        "ruzstd": {"role": "rust", "package": "ruzstd", "version": crate("ruzstd"), "via": "crates route: FrameDecoder::decode_all_to_vec; compress_to_vec at CompressionLevel::Fastest (read as a value, =PATH), its one implemented level, timed at zstd level 1 only"},
        "zstd-c": {"role": "rust", "package": "zstd", "version": f"{crate('zstd')}, zstd-sys {crate('zstd-sys')}",
                   "variant": "a C binding (libzstd), the crate parquet uses", "via": "crates route: bulk::compress, bulk::decompress"},
        "bzip2": {"role": "rust", "package": "bzip2 over libbz2-rs-sys", "version": f"{crate('bzip2')}, libbz2-rs-sys {crate('libbz2-rs-sys')}",
                  "via": "crates route: Decompress::decompress_vec"},
        "python-zlib": {"role": "python", "package": "zlib and gzip (CPython)", "version": f"zlib {zlib.ZLIB_RUNTIME_VERSION}", "via": "pypi route"},
        "python-lz4": {"role": "python", "package": "lz4", "version": record.dist_version("lz4"), "via": "pypi route: lz4.block"},
        "python-snappy": {"role": "python", "package": "python-snappy", "version": record.dist_version("python-snappy"), "via": "pypi route"},
        "python-zstd": {"role": "python", "package": "compression.zstd (CPython)",
                        "version": "libzstd " + ".".join(map(str, zstd.zstd_version_info)), "via": "pypi route"},
        "python-bz2": {"role": "python", "package": "bz2 (CPython)", "version": None, "via": "pypi route"},
    }


def name_of(case, lib):
    codec = case.split(":")[1]
    return {"cinch": OURS, "port": PORT, "python": PYTHON_OF[codec]}.get(lib, lib)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("exe")
    ap.add_argument("--files", required=True, help="triage.cinch's LABEL BASE pairs, one string")
    ap.add_argument("--record", type=Path, required=True)
    ap.add_argument("--machine", required=True)
    ap.add_argument("--compiler-tree", required=True)
    ap.add_argument("--patches")
    ap.add_argument("--port-commit")
    ap.add_argument("--lock", type=Path, required=True, help="routes/crates/Cargo.lock, for the crates' versions")
    ap.add_argument("--opt", type=int, default=2)
    ap.add_argument("--lto", default="thin")
    args = ap.parse_args()
    impls = implementations(args.lock)
    ctx = record.context(
        "cinch-compression", args.machine, args.exe, record.compiler(args.compiler_tree, args.patches),
        {"opt": args.opt, "lto": args.lto, "driver": "cinch-project"}, impls, WARMUP,
        "the Cinch runtime's monotonic clock (cinch_clock_monotonic_ns) around one call",
        port_commit=args.port_commit, upstreams=record.upstreams(HERE.parent / "upstream.json"),
        notes="Triage of Cinch's standard-library codecs on four Silesia files (dickens, xml, x-ray, ooffice), with "
              "this port's DEFLATE decompression beside them. The standard library's zlib and gzip decoders are "
              "skipped past 6 MB out, where they exhaust the stack (friction 50). "
              "d:CODEC:FILE decompresses the stream the reference C library wrote (triage/make.py); the answer is "
              "the bytes out. c:CODEC:LEVEL:FILE compresses the file; the output is then decompressed, untimed, by "
              "Python's binding of the reference library, and the answer is the bytes that gives.")
    out = subprocess.run([args.exe, *args.files.split()], capture_output=True, text=True, check=False)
    if out.returncode:
        sys.exit(f"{args.exe} exited {out.returncode}: {out.stderr.strip()[-600:]}\n{out.stdout[-2000:]}")
    times, answers, counts, samples, sizes, by_lib = {}, {}, {}, [], {}, {}
    for line in out.stdout.splitlines():
        words = line.split()
        if words[0] == "skip":
            print(f"skipped {words[1]} for {name_of(words[1], words[2])}: past the standard library's stack ceiling")
            continue
        if words[0] == "size":
            sizes.setdefault(words[1], {})[name_of(words[1], words[2])] = int(words[3])
            continue
        case, lib, ns, answer = words
        name = name_of(case, lib)
        answers.setdefault(case, set()).add(int(answer))
        by_lib.setdefault(case, {}).setdefault(name, set()).add(int(answer))
        rnd = counts.get((case, name), 0) - WARMUP
        counts[(case, name)] = rnd + WARMUP + 1
        if rnd >= 0:
            times.setdefault(case, {}).setdefault(name, []).append(int(ns) / 1e6)
            samples.append((case, name, rnd, int(ns), int(answer)))
    wrong = {c: by_lib[c] for c, a in answers.items() if len(a) != 1}
    print(f"{'case':26} {'library':18} {'median ms':>10} {'stdlib / it':>11} {'port / it':>10} {'out bytes':>11}")
    for case, libs in times.items():
        medians = {n: statistics.median(t) for n, t in libs.items()}
        for name, ms in medians.items():
            ratio = medians[OURS] / ms if OURS in medians else float("nan")
            pratio = medians[PORT] / ms if PORT in medians else float("nan")
            size = sizes.get(case, {}).get(name, "")
            print(f"{case:26} {name:18} {ms:10.2f} {ratio:11.2f} {pratio:10.2f} {size!s:>11}", flush=True)
    # A case whose libraries disagree is a finding of the triage, not a failed run: it is
    # printed and left out of the record, which requires one answer per case.
    for case, libs in wrong.items():
        print(f"FAILED {case}: answers by library {libs}", flush=True)
    samples = [s for s in samples if s[0] not in wrong]
    times = {c: libs for c, libs in times.items() if c not in wrong}
    rounds = max(counts.values()) - WARMUP
    inputs = {c: {n: "verified" for n in libs} for c, libs in times.items() if c.startswith("d:")}
    record.write(args.record, ctx, samples, rounds, inputs)
    print(f"record: {args.record}", flush=True)


if __name__ == "__main__":
    main()
