#!/usr/bin/env python3
"""Run compare.cinch's executable, report each library's median per case, and write the record.

The program times the five codecs beside their Rust crates and Python packages in its own
process, one call per case and round (compare.cinch). This launches it 10 times, the method's
independent unit (cinch-ports portbench/README.md, "Integrity"), drops each launch's first round
as warm-up, and prints every library's median time per case and its ratio to ours. The libraries
must give the same answer, or the run fails. cinch-protobuf's bench/compare.py, adapted.

The record, portbench's form (bench/record.py, a copy), holds the context and every measured round.

Usage: compare.py COMPARE_EXE --files "LABEL BASE ..." --record PATH --machine NAME [--host NAME]
                  --compiler-tree DIR [--patches DIR] [--port-commit C] [--launches N] [--rounds N]
"""

import argparse
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # python3 -I leaves the script's own directory off the path
import record  # noqa: E402 - bench/record.py, beside this file

OURS = "cinch-compression"
WARMUP = 1
LAUNCHES = 10
# Name in the record -> crate, and how the program reaches it.
CRATES = {
    "flate2": "its Read adapters over zlib-rs, into a growing Vec",
    "lz4_flex": "lz4_flex::block, the output's size given",
    "snap": "snap::raw",
    "ruzstd": "FrameDecoder::decode_all_to_vec, into a Vec with the output's room, built without its default feature hash",
    "bzip2": "Decompress::decompress_vec over libbz2-rs-sys, into a Vec with the output's room",
}
# Name in the record -> installed distribution, None for the standard library's.
PYTHON = {"zlib": None, "gzip": None, "lz4": "lz4", "python-snappy": "python-snappy", "compression.zstd": None, "bz2": None}


def implementations():
    lock = HERE.parent / "routes" / "crates" / "Cargo.lock"
    route = record.cargo_profile(HERE.parent / "routes" / "crates" / "Cargo.toml")
    python = "{}.{}.{}".format(*sys.version_info[:3])
    out = {OURS: {"role": "cinch", "package": OURS, "version": None, "build": {"opt_level": 2, "lto": "thin"}}}
    for name, via in CRATES.items():
        out[name] = {"role": "rust", "package": name, "version": record.crate_version(lock, name), "build": route,
                     "via": f"cinch-bindings' crates route: {via}"}
    out["zstd-c"] = {"role": "rust", "package": "zstd", "version": record.crate_version(lock, "zstd"), "build": route,
                     "variant": "libzstd in C, through its Rust binding", "via": "cinch-bindings' crates route: zstd::bulk"}
    for name, dist in PYTHON.items():
        out[name] = {"role": "python", "package": dist or name, "version": record.dist_version(dist) if dist else python,
                     "via": "cinch-bindings' pypi route" + ("" if dist else ", Python's standard library")}
    return out


def launch(exe, files, rounds, n):
    """The measured samples of one launch, numbered `n`, as record.py takes them, and the
    compressed sizes it printed."""
    env = {**os.environ, **({"PORTBENCH_ROUNDS": str(rounds)} if rounds else {})}
    out = subprocess.run([exe, *files], capture_output=True, text=True, check=False, env=env)
    if out.returncode:
        sys.exit(f"{exe} exited {out.returncode}: {out.stderr.strip()[-400:]}\n{out.stdout[-400:]}")
    counts, samples, sizes = {}, [], {}
    for line in out.stdout.splitlines():
        if line.startswith("size "):
            _, case, name, size = line.split()
            sizes[case, name] = int(size)
            continue
        case, name, ns, thread, process, cpu0, cpu1, answer = line.split()
        rnd = counts.get((case, name), 0) - WARMUP
        counts[case, name] = rnd + WARMUP + 1
        if rnd >= 0:
            samples.append({"case": case, "implementation": name, "round": rnd, "ns": int(ns),
                            "answer": int(answer), "cpu_time": int(thread), "process_cpu_time": int(process),
                            "cpus": (int(cpu0), int(cpu1)), "launch": n})
    return samples, sizes


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("exe")
    ap.add_argument("--files", required=True, help="compare's command line: LABEL BASE pairs")
    ap.add_argument("--record", type=Path, required=True, help="write the run's record here")
    ap.add_argument("--machine", required=True, help="the VM's name")
    ap.add_argument("--host", help="the physical machine the VM runs on, which the VM cannot see")
    ap.add_argument("--launches", type=int, default=LAUNCHES, help=f"times the program is launched (default {LAUNCHES})")
    ap.add_argument("--rounds", type=int, help="rounds per launch, the warm-up included (default: compare.cinch's 11)")
    ap.add_argument("--compiler-tree", required=True, help="the Stage 3 tree compare.cinch was built with")
    ap.add_argument("--patches", help="the directory of patches that tree was built with")
    ap.add_argument("--port-commit", help="the port's commit, as the workstation read it")
    ap.add_argument("--opt", type=int, default=2)
    ap.add_argument("--lto", default="thin")
    args = ap.parse_args()
    files = args.files.split()
    sizes = {label: os.path.getsize(base) for label, base in zip(files[::2], files[1::2], strict=True)}
    impls = implementations()
    ctx = record.context(
        OURS, args.machine, args.exe, record.compiler(args.compiler_tree, args.patches),
        {"opt": args.opt, "lto": args.lto, "driver": "cinch-project"}, impls, WARMUP,
        "portbench's clocks (clocks.rs) around one call: CLOCK_MONOTONIC as real_time, the calling "
        "thread's CPU time as cpu_time, the process's as process_cpu_time",
        port_commit=args.port_commit, host=args.host, upstreams=record.upstreams(HERE.parent / "upstream.json"))
    samples, packed = [], {}
    for n in range(args.launches):
        began = time.monotonic()
        got, out = launch(args.exe, files, args.rounds, n)
        print(f"launch {n}: {time.monotonic() - began:.1f} s", flush=True)
        samples += got
        packed |= out
    cases = dict.fromkeys(s["case"] for s in samples)
    wrong = {c: a for c in cases if len(a := {s["answer"] for s in samples if s["case"] == c}) != 1 or min(a) <= 0}
    if wrong or not samples:
        sys.exit(f"the libraries disagree, a call failed, or nothing was measured: {wrong}")
    print(f"{'case':28} {'library':18} {'median ms':>10} {'x ours':>8}  bytes compressed to")
    for case in cases:
        medians = {n: statistics.median(s["ns"] / 1e6 for s in samples if (s["case"], s["implementation"]) == (case, n))
                   for n in impls if any((s["case"], s["implementation"]) == (case, n) for s in samples)}
        for name, ms in medians.items():
            print(f"{case:28} {name:18} {ms:10.2f} {ms / medians[OURS]:8.2f}  {packed.get((case, name), '')}", flush=True)
    ctx["notes"] = (
        "Whole Silesia files (" + ", ".join(f"{k} {v:,} bytes" for k, v in sizes.items()) + "), one call each. Every "
        "decompressor reads the stream the reference C library wrote (triage/make.py); checks.json says what each checks. zlib and "
        "gzip outputs grow as they are read on every side; ruzstd, bzip2 and the zstd crate are given the output's "
        "room, which ours are not. Compressors differ in how small they make a file, in bytes: "
        + "; ".join(f"{c} {n} {b:,}" for (c, n), b in packed.items()) + ".")
    reads = {c: {n: "verified" for n in impls} for c in cases if "/compress/" not in c}
    record.write(args.record, ctx, samples, 1 + max(s["round"] for s in samples), reads)
    print(f"record: {args.record}; unmet: {ctx['method']['unmet'] or 'nothing'}", flush=True)


if __name__ == "__main__":
    main()
