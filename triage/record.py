# Copied unchanged from private-runner portbench/record.py at 857006411; copy it again rather than edit it here.
"""The results record a Cinch port's bench run writes on the VM (portbench/README.md).

Standard library only, since it runs in the VM's build sandbox beside the port's compare.py.
Every port carries this file at bench/record.py, copied unchanged from private-runner's
portbench/record.py; portbench/render.py warns when a port's copy differs from it.

A record is Google Benchmark's JSON: `context`, describing the run, and `benchmarks`, one
entry per measured repetition (`run_type` "iteration"), so the raw samples are the record
and every summary is computed from them later. The extensions this adds to both are listed
in portbench/README.md and checked by portbench/record.schema.json.
"""

import datetime
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import tomllib
from pathlib import Path

FORMAT = "cinch-portbench/1"
ROLES = ("cinch", "rust", "python")
INPUTS = ("verified", "trusted")


def crate_version(lockfile, name):
    """The version of crate `name` that a Cargo.lock pins, or None."""
    with open(lockfile, "rb") as f:
        packages = tomllib.load(f).get("package", [])
    versions = sorted({p["version"] for p in packages if p["name"] == name})
    return ", ".join(versions) or None


def dist_version(name):
    """The installed version of Python distribution `name`, or None."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def git(tree, *args):
    out = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(tree), *args],
                         capture_output=True, text=True, check=False)
    return out.stdout.strip() if out.returncode == 0 else None


def upstreams(path):
    """The port's upstream pins from its upstream.json (private-runner README, "Tracking
    upstream"): {name: {"repo", "tag", "commit", "roles"}}, so a record says which upstream it
    was measured against. {} when the port has no upstream.json."""
    try:
        doc = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return {}
    return {name: {k: u.get(k) for k in ("repo", "tag", "commit", "roles")}
            for name, u in doc["upstreams"].items()}


def compiler(tree, patches_dir=None, name="Cinch Stage 3"):
    """What built the port: the compiler tree's upstream revision and the patches applied to it.

    The patches are the files in `patches_dir` (the series the tree was built with), each with
    its SHA-256, and the SHA-256 of the tree's diff from its revision, so two runs that claim the
    same series can be checked to have built the same compiler."""
    patches = []
    if patches_dir and Path(patches_dir).is_dir():
        for p in sorted(Path(patches_dir).glob("*.patch")):
            patches.append({"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    diff = git(tree, "diff", "HEAD")
    return {
        "name": name,
        "tree": str(tree),
        "upstream_rev": git(tree, "rev-parse", "HEAD"),
        "upstream_date": git(tree, "log", "-1", "--format=%cs"),
        "patches": patches,
        "tree_diff_sha256": hashlib.sha256(diff.encode()).hexdigest() if diff else None,
    }


def cpu_model():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def context(port, machine, executable, compiler_info, build, implementations, warmup_rounds, clock, notes="",
            port_commit=None, sources=None, upstreams=None):
    """The record's `context`: Google Benchmark's keys first, then ours (portbench/README.md).
    `port_commit` is the port's commit as the workstation's infra script read it, `-dirty`
    appended when the shipped tree held uncommitted changes. `sources` maps each other
    repository the build read (the bindings, the patch series) to its commit, read the same way.
    `upstreams` is the port's pins, as `upstreams(path)` reads them from its upstream.json.

    `implementations` maps each implementation's name to {"role": cinch|rust|python, "package",
    "version", and optionally "variant" (a second way to the same library, left out of the
    tally) and "via" (how the bench reaches it)}."""
    for name, impl in implementations.items():
        if impl.get("role") not in ROLES:
            raise ValueError(f"{name}: role must be one of {ROLES}")
    return {
        "date": datetime.datetime.now(datetime.UTC).astimezone().isoformat(timespec="seconds"),
        "host_name": platform.node(),
        "executable": str(executable),
        "num_cpus": os.cpu_count(),
        "load_avg": list(os.getloadavg()),
        "library_build_type": "release",
        "format": FORMAT,
        "port": port,
        "port_commit": port_commit,
        "sources": sources or {},
        "upstreams": upstreams or {},
        "machine": machine,
        "cpu_model": cpu_model(),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "compiler": compiler_info,
        "build": build,
        "implementations": implementations,
        "warmup_rounds": warmup_rounds,
        "clock": clock,
        "notes": notes,
    }


def benchmarks(samples, rounds, inputs=None):
    """Google Benchmark entries from `samples`, (case, implementation, round, ns, answer) per
    measured repetition. Every implementation of a case must give the same answer. `inputs`
    maps a case to {implementation: "verified" or "trusted"} where the case reads input: whether
    that implementation checks the input before trusting it (verified) or reads it as known
    good (trusted)."""
    inputs = inputs or {}
    for case, impls in inputs.items():
        for impl, kind in impls.items():
            if kind not in INPUTS:
                raise ValueError(f"{case}/{impl}: input must be one of {INPUTS}")
    answers = {}
    for case, impl, _, _, answer in samples:
        answers.setdefault(case, {}).setdefault(answer, []).append(impl)
    wrong = {c: a for c, a in answers.items() if len(a) != 1}
    if wrong:
        raise ValueError(f"the implementations disagree: {wrong}")
    return [
        {
            "name": f"{case}/{impl}",
            "run_name": f"{case}/{impl}",
            "run_type": "iteration",
            "repetitions": rounds,
            "repetition_index": rnd,
            "threads": 1,
            "iterations": 1,
            "real_time": ns,
            "time_unit": "ns",
            "case": case,
            "implementation": impl,
            "answer": answer,
            **({"input": inputs[case][impl]} if impl in inputs.get(case, {}) else {}),
        }
        for case, impl, rnd, ns, answer in samples
    ]


def write(path, ctx, samples, rounds, inputs=None):
    """Write the record to `path`, strict JSON, keys in a fixed order."""
    record = {"context": ctx, "benchmarks": benchmarks(samples, rounds, inputs)}
    Path(path).write_text(json.dumps(record, indent=1, allow_nan=False) + "\n")
    return record
