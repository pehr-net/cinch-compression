# Copied unchanged from portbench/record.py at f5f1d591; copy it again rather than edit it here.
"""The results record a Cinch port's bench run writes on the VM (portbench/README.md).

Standard library only, since it runs in the VM's build sandbox beside the port's compare.py.
Every port carries this file at bench/record.py, copied unchanged from portbench/record.py
with a first line naming the commit; portbench/render.py warns when a port's copy differs.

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
import re
import subprocess
import time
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


# Cargo's release profile where a manifest leaves a key out (the Cargo Book, "Profiles").
CARGO_RELEASE = {"opt_level": 3, "lto": False, "codegen_units": 16, "panic": "unwind"}


def cargo_profile(manifest, profile="release"):
    """How cargo builds the crate at `manifest` in `profile`, called where the build ran, with its environment:
    {"opt_level", "lto", "codegen_units", "panic", "target_cpu"}. Each is what cargo takes: a CARGO_PROFILE_ variable
    before the manifest, and cargo's documented default where neither says. `lto` is cargo's name for it: "thin-local"
    (cargo's default, `lto = false`: within the crate only), "off", "thin" or "fat" (`lto = true`). `target_cpu` is the
    one the flags cargo hands rustc name (`cargo_flags`), or the one rustc says it takes without; left out where there is
    no rustc to ask."""
    with open(manifest, "rb") as f:
        table = tomllib.load(f).get("profile", {}).get(profile, {})
    said = {k: os.environ.get(f"CARGO_PROFILE_{profile}_{k}".upper()) or table.get(k.replace("_", "-"), default)
            for k, default in CARGO_RELEASE.items()}
    lto = str(said["lto"]).lower()
    cpu = re.findall(r"target-cpu=(\S+)", " ".join(cargo_flags(manifest)))
    cpu = cpu[-1] if cpu else rustc_cpu()
    number = {k: int(said[k]) if str(said[k]).isdigit() else said[k] for k in ("opt_level", "codegen_units")}
    return {**number, "lto": {"false": "thin-local", "true": "fat"}.get(lto, lto), "panic": said["panic"],
            **asked(cpu)}


def asked(cpu):
    """A CPU target a compiler named when asked with the build's flags; nothing where none answered. The build's own
    report of it is marked "built" (`built`)."""
    return {"target_cpu": cpu, "target_cpu_from": "asked"} if cpu else {}


def rustc_cpu():
    """The CPU rustc compiles for when no flag names one, in its own words, or None."""
    try:
        said = subprocess.run([os.environ.get("RUSTC") or "rustc", "--print", "target-cpus"], capture_output=True, text=True)
    except OSError:
        return None
    return next((x.split()[0] for x in said.stdout.splitlines() if "default target CPU" in x), None)


def clang_cpu(flags=()):
    """The CPU the clang that cinch-project calls compiles for with `flags`, in its own words, or None: `-###` prints
    the compile it would run, which names the CPU whether a flag chose it or not."""
    try:
        said = subprocess.run([os.environ.get("CINCH_CLANG") or "clang", *flags, "-###", "-c", "-x", "c", "/dev/null"],
                              capture_output=True, text=True)
    except OSError:
        return None
    named = re.search(r'"-target-cpu" "([^"]+)"', said.stderr)
    return named[1] if named else None


def cargo_flags(manifest):
    """The flags cargo gives rustc for the crate at `manifest`: the environment's, which replace any file's, else every
    `rustflags` of the `.cargo/config.toml` files from the crate's directory up, and of cargo's home."""
    for name, sep in (("CARGO_ENCODED_RUSTFLAGS", "\x1f"), ("RUSTFLAGS", None)):
        if os.environ.get(name):
            return os.environ[name].split(sep)
    places = [p / ".cargo" for p in Path(manifest).resolve().parents] + [Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")]
    out = []
    for path in dict.fromkeys(p / n for p in reversed(places) for n in ("config", "config.toml")):
        if path.is_file():
            table = tomllib.loads(path.read_text())
            for t in [table.get("build", {}), *table.get("target", {}).values()]:
                said = t.get("rustflags", []) if isinstance(t, dict) else []
                out += said.split() if isinstance(said, str) else said
    return out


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
    """The port's upstream pins from its upstream.json (the kit's README, "upstream.json"):
    {name: {"repo", "tag", "commit", "roles"}}, so a record says which upstream it was measured
    against; one pinned as an archive has null for repo and commit, and its url and sha256. {} when
    the port has no upstream.json."""
    try:
        doc = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return {}
    return {name: {k: u.get(k) for k in ("repo", "tag", "commit", "roles")} | {k: u[k] for k in ("url", "sha256") if k in u}
            for name, u in doc["upstreams"].items()}


def upstream_base(tree, patches):
    """The upstream commit under `patches` in the compiler's tree: below the commits that carry them,
    one each and in order, where the tree committed them; its HEAD where it has none, or holds them
    as uncommitted changes; None where the tree does not bear out the patches it is said to have."""
    log = (git(tree, "log", "--first-parent", f"-{len(patches) + 1}", "--format=%H%x09%s") or "").splitlines()
    commits = [line.partition("\t")[::2] for line in log]
    if not commits:
        return None
    def carries(subject, p):
        return bool(p.get("subject")) and subject.startswith(p["subject"])

    top = commits[:len(patches)][::-1]
    if len(commits) == len(patches) + 1 and all(carries(s, p) for p, (_, s) in zip(patches, top)):
        return commits[-1][0]
    if any(carries(s, p) for p in patches for _, s in commits):
        return None  # some patches are commits here and some are not
    return commits[0][0] if git(tree, "diff", "HEAD", "--name-only") else None


def compiler(tree, patches_dir=None, name="Cinch Stage 3"):
    """What built the port: the compiler tree's upstream revision and the patches applied to it.

    The patches are the files in `patches_dir` (the series the tree was built with), each with
    its SHA-256 and its one-line subject, and the SHA-256 of the tree's diff from its revision,
    so two runs that claim the same series can be checked to have built the same compiler. The
    compiler is named by these hashes alone, never by where its tree sits on a machine."""
    patches = []
    if patches_dir and Path(patches_dir).is_dir():
        for p in sorted(Path(patches_dir).glob("*.patch")):
            data = p.read_bytes()
            entry = {"file": p.name, "sha256": hashlib.sha256(data).hexdigest()}
            if subject := patch_subject(data):
                entry["subject"] = subject
            patches.append(entry)
    base = upstream_base(tree, patches)
    diff = git(tree, "diff", base or "HEAD")
    return {
        "name": name,
        "upstream_rev": base,
        "upstream_date": git(tree, "log", "-1", "--format=%cs", base) if base else None,
        "patches": patches,
        "tree_diff_sha256": hashlib.sha256(diff.encode()).hexdigest() if diff else None,
    }


def patch_subject(data):
    """A patch's `Subject:` line, without its `[PATCH]` tag; None when it has none."""
    for line in data.decode("utf-8", "replace").splitlines():
        if line.startswith("Subject:"):
            return re.sub(r"^\[PATCH[^\]]*\]\s*", "", line[len("Subject:"):].strip()) or None
        if line.startswith(("diff --git", "--- ")):
            return None
    return None


def cpu_model():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def _lscpu(field):
    out = subprocess.run(["lscpu"], capture_output=True, text=True, check=False).stdout
    for line in out.splitlines():
        if line.startswith(field + ":"):
            return line.split(":", 1)[1].strip()
    return None


def stat():
    """The machine's CPU time so far from /proc/stat's first line, in clock ticks, by kind;
    `steal` is the time a virtual CPU was ready to run but the hypervisor ran something else."""
    kinds = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
    line = (_read("/proc/stat") or "cpu").splitlines()[0].split()[1:]
    return {k: int(v) for k, v in zip(kinds, line, strict=False)}


def _own():
    """CPU seconds this process and the children it has waited for have used, and the monotonic
    time now: what write() subtracts from the machine's busy time to see what else ran."""
    t = os.times()
    return [t.user + t.system + t.children_user + t.children_system, time.monotonic()]


def place(host=None):
    """Where the run sits: what the machine is and what it lets a run control (README.md,
    "Integrity"). `host` is the physical machine a VM runs on, which the guest cannot see and
    the runner names. A field the machine does not show is None, never a guess."""
    cpufreq = Path("/sys/devices/system/cpu/cpu0/cpufreq")
    microcode = None
    for line in (_read("/proc/cpuinfo") or "").splitlines():
        if line.startswith("microcode"):
            microcode = line.split(":", 1)[1].strip()
            break
    cgroup = (_read("/proc/self/cgroup") or "").rpartition(":")[2]
    return {
        "host": host,
        "hypervisor": _lscpu("Hypervisor vendor"),
        "microcode": microcode,
        "clocksource": _read("/sys/devices/system/clocksource/clocksource0/current_clocksource"),
        "cpufreq_governor": _read(cpufreq / "scaling_governor") if cpufreq.is_dir() else None,
        "cpus_allowed": sorted(os.sched_getaffinity(0)),
        "cgroup_cpu_max": _read(f"/sys/fs/cgroup{cgroup}/cpu.max") if cgroup else None,
    }


def built(program):
    """How cinch-project built `program`, from the note it leaves beside it, PROGRAM.build.json: {"opt", "lto",
    "target_cpu", "scalar_imports"}, each only where the note says it, and `scalar_imports` (whether the program got the
    standard library's arithmetic at each call site) None where there is no note, or the note is another build's."""
    try:
        note = json.loads(Path(f"{program}.build.json").read_text())
        mine = note["sha256"] == hashlib.sha256(Path(program).read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError, TypeError):
        mine = False
    if not mine:
        return {"scalar_imports": None}
    out = {k: note[k] for k in ("opt", "lto", "target_cpu") if note.get(k) is not None}
    if "target_cpu" in out:
        out["target_cpu_from"] = "built"
    return {**out, "scalar_imports": note.get("scalar_imports")}


def driver(path=None):
    """Which build of the driver made the programs: {"driver_key": the key of its sources, from the path the runner
    gives (`path`, or $CINCH_PROJECT), "driver_sha256": the program's own hash}; None for what isn't there."""
    path = path or os.environ.get("CINCH_PROJECT")
    key = re.search(r"\.driver/([^/]+)/", path or "")
    there = path and Path(path).is_file()
    return {"driver_key": key and key[1], "driver_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest() if there else None}


def context(port, machine, executable, compiler_info, build, implementations, warmup_rounds, clock, notes="",
            port_commit=None, sources=None, upstreams=None, host=None, subject=None, cases=None):
    """The record's `context`: Google Benchmark's keys first, then ours (portbench/README.md).
    `port_commit` is the port's commit as the workstation's infra script read it, `-dirty`
    appended when the shipped tree held uncommitted changes. `sources` maps each other
    repository the build read (the bindings, the patch series) to its commit, read the same way.
    `upstreams` is the port's pins, as `upstreams(path)` reads them from its upstream.json.
    `build` gains the driver's key and hash, and what the driver's note beside `executable`, a path the program is still at, says (`built`), and
    the CPU clang says it compiles for (`clang_cpu`); a bench that gives cinch-project a `--clang-flag` lists it in `build["clang_flags"]`.
    `subject` says what the bench measures, in words a reader without the port's README follows
    ("verify and read an Arrow file footer"), and `cases` maps each case's name to a line saying
    what it times ("sum of 1 M int64 values"); a report's titles and rows are made from them.

    `implementations` maps each implementation's name to {"role": cinch|rust|python, "package",
    "version", and optionally "variant" (a second way to the same library, left out of the
    tally), "via" (how the bench reaches it) and "build" ({"opt_level", "lto", "codegen_units", "panic", "target_cpu"},
    each optional: how it was compiled, so a reader can check LTO parity)}. `host` goes to
    place(), default the runner's PORT_HOST. `timing` is whether the runner ran the step as
    timing, from PORT_TIMING (README.md, "Integrity"). The context also holds /proc/stat at its making, from which write() takes the
    run's own steal time."""
    for name, impl in implementations.items():
        if impl.get("role") not in ROLES:
            raise ValueError(f"{name}: role must be one of {ROLES}")
    return {
        "date": datetime.datetime.now(datetime.UTC).astimezone().isoformat(timespec="seconds"),
        "host_name": platform.node(),
        "executable": Path(executable).name,  # the program's name; where it was built is the runner's
        "num_cpus": os.cpu_count(),
        "load_avg": list(os.getloadavg()),
        "library_build_type": "release",
        "format": FORMAT,
        "port": port,
        "port_commit": port_commit,
        "sources": sources or {},
        "upstreams": upstreams or {},
        "machine": machine,
        "timing": os.environ.get("PORT_TIMING") == "1",
        "cpu_model": cpu_model(),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "compiler": compiler_info,
        "build": {**asked(clang_cpu(build.get("clang_flags", []))), **build, **driver(), **built(executable)},
        "implementations": implementations,
        "warmup_rounds": warmup_rounds,
        "clock": clock,
        "notes": notes,
        "subject": subject,
        "cases": cases or {},
        "checks": checks(),
        "place": place(host if host is not None else os.environ.get("PORT_HOST")),
        "stat_start": stat(),
        "own_start": _own(),
    }


# A sample's fields, by name. A tuple sample gives the first five in this order, optionally
# followed by cpu_time, process_cpu_time and cpus; a dict sample names any of them.
SAMPLE = ("case", "implementation", "round", "ns", "answer", "cpu_time", "process_cpu_time", "cpus", "launch")


def checks(path=None):
    """What each implementation checks of the input it is given, from the port's bench/checks.json, beside this file
    (README.md, "What each side checks"): {CASE: {implementation: {"checks": [what it checks], "read": where in its
    source that was read, and at which version}}}. CASE is a case's name, a prefix of names ending in `/`, or `*`.
    {} when the port has none."""
    path = Path(path) if path else Path(__file__).with_name("checks.json")
    return stated(json.loads(path.read_text())) if path.is_file() else {}


def stated(table):
    """`table`, a checks.json as read, or a ValueError saying what is wrong with it."""
    for case, impls in table.items():
        for impl, said in impls.items():
            if (not isinstance(said, dict) or set(said) != {"checks", "read"} or not isinstance(said["checks"], list)
                    or not all(isinstance(c, str) and c for c in said["checks"]) or not isinstance(said["read"], str) or not said["read"]):
                raise ValueError(f'checks.json, {case}/{impl}: {{"checks": [what it checks], "read": where in its source, and at which version}}')
    return table


def checks_of(table, case):
    """{implementation: its row} of `case` in a checks table: its own name's, else its longest prefix's, else `*`'s."""
    keys = [k for k in table if k == case or (k.endswith("/") and case.startswith(k)) or k == "*"]
    return table[max(keys, key=lambda k: (k != "*", len(k)))] if keys else {}


def _sample(s):
    return dict(s) if isinstance(s, dict) else dict(zip(SAMPLE, s, strict=False))


def benchmarks(samples, rounds, inputs=None):
    """Google Benchmark entries from `samples`, one per measured repetition: case,
    implementation, round, wall ns and answer, and where the port reads them with
    portbench/clocks.rs, the calling thread's CPU ns (`cpu_time`, as Google Benchmark's), the
    process's (`process_cpu_time`) and the (start, end) CPU the call ran on (`cpus`). With
    `launch`, the process the sample came from, numbered from 0: a run that launches its
    program several times pairs rounds within a launch, and `repetition_index` counts across
    them (launch x rounds + round). Every implementation of a case must give the same answer.
    `inputs` maps a case to {implementation: "verified" or "trusted"} where the case reads
    input: whether that implementation checks the input before trusting it (verified) or reads
    it as known good (trusted). What it checks is in checks.json, which a report goes by."""
    inputs = inputs or {}
    for case, impls in inputs.items():
        for impl, kind in impls.items():
            if kind not in INPUTS:
                raise ValueError(f"{case}/{impl}: input must be one of {INPUTS}")
    samples = [_sample(s) for s in samples]
    answers = {}
    for s in samples:
        answers.setdefault(s["case"], {}).setdefault(s["answer"], []).append(s["implementation"])
    wrong = {c: a for c, a in answers.items() if len(a) != 1}
    if wrong:
        raise ValueError(f"the implementations disagree: {wrong}")
    launches = 1 + max((s.get("launch", 0) for s in samples), default=0)
    return [_entry(s, rounds, launches, inputs) for s in samples]


def _entry(s, rounds, launches, inputs):
    case, impl = s["case"], s["implementation"]
    launch = s.get("launch")
    entry = {
        "name": f"{case}/{impl}",
        "run_name": f"{case}/{impl}",
        "run_type": "iteration",
        "repetitions": rounds * launches,
        "repetition_index": s["round"] + rounds * (launch or 0),
        "threads": 1,
        "iterations": 1,
        "real_time": s["ns"],
        "time_unit": "ns",
        "case": case,
        "implementation": impl,
        "answer": s["answer"],
    }
    if impl in inputs.get(case, {}):
        entry["input"] = inputs[case][impl]
    for key in ("cpu_time", "process_cpu_time"):
        if s.get(key) is not None:
            entry[key] = s[key]
    if s.get("cpus") is not None:
        entry["cpus"] = list(s["cpus"])
    if launch is not None:
        entry["launch"], entry["round"] = launch, s["round"]
    return entry


# The reviewed method (README.md, "Integrity"): what a record must hold, and what its run must
# have met, for its figures to carry no "Preliminary" label. Each threshold is the review's
# finding; README.md gives the measurement behind it.
METHOD = {
    "name": "portbench/1",
    "reviewed": "2026-12-23",
    "launches": 10,          # independent launches of the program, the unit of every interval
    "rounds": 10,            # measured rounds per launch, after at least one warm-up round
    "steal_share": 0.01,     # most of the machine's CPU ticks the hypervisor may take during the run
    "others": 1.0,           # most CPUs, on average, that anything but the bench may keep busy meanwhile
    "margin": 0.05,          # how far beyond 1 a ratio's interval must lie for a difference to be called
    # A figure is timed only by a step the runner ran as timing: on a machine the user gave the
    # timing role, inside a timing window (the kit's README, "Runners"). Which machines those are
    # is the user's runner configuration, never a name here.
}


def others_busy(ctx):
    """CPUs kept busy on average during the run by anything but the bench and its launches:
    the machine's busy ticks less the bench's own CPU time, over the run's length. None when
    the record does not hold what it needs."""
    d = ctx.get("during") or {}
    if "own_cpu_seconds" not in d or not d.get("seconds"):
        return None
    t = d["ticks"]
    busy = sum(t.get(k, 0) for k in ("user", "nice", "system", "irq", "softirq")) / d["ticks_per_second"]
    return max(0.0, (busy - d["own_cpu_seconds"]) / d["seconds"])


def method_failures(record):
    """What keeps `record` from meeting METHOD, as sentences; empty when it meets it. Run by
    write() before it stamps `review`, and again by every reader, so a record cannot claim it."""
    ctx, entries = record["context"], record["benchmarks"]
    failed = []
    # A record written before records said `timing` was checked for its machine when written,
    # so its review stands on that; write() drops any review before checking, so a new record
    # must say it.
    if not ctx.get("timing") and not ("timing" not in ctx and ctx.get("review")):
        failed.append(f"timed on {ctx.get('machine')} by a step the runner did not run as timing")
    if ctx.get("warmup_rounds", 0) < 1:
        failed.append("no warm-up round")
    launches = {}
    for e in entries:
        launches.setdefault((e["case"], e["implementation"]), {}).setdefault(e.get("launch", 0), 0)
        launches[(e["case"], e["implementation"])][e.get("launch", 0)] += 1
    fewest = min((len(v) for v in launches.values()), default=0)
    if fewest < METHOD["launches"]:
        failed.append(f"{fewest} launches, under {METHOD['launches']}")
    rounds = min((n for v in launches.values() for n in v.values()), default=0)
    if rounds < METHOD["rounds"]:
        failed.append(f"{rounds} measured rounds in a launch, under {METHOD['rounds']}")
    if any("cpu_time" not in e or "process_cpu_time" not in e for e in entries):
        failed.append("CPU times not recorded for every call")
    place = ctx.get("place") or {}
    for key in ("microcode", "clocksource"):
        if not place.get(key):
            failed.append(f"place.{key} not recorded")
    if not ctx.get("cpu_model"):
        failed.append("cpu_model not recorded")
    if place.get("hypervisor") and not place.get("host"):
        failed.append("a VM's host not named")
    ticks = (ctx.get("during") or {}).get("ticks")
    if not ticks:
        failed.append("the run's CPU ticks not recorded")
    elif ticks.get("steal", 0) > METHOD["steal_share"] * max(1, sum(ticks.values())):
        failed.append(f"steal {ticks['steal']} of {sum(ticks.values())} ticks, over {METHOD['steal_share']:.0%}")
    others = others_busy(ctx)
    if others is None:
        failed.append("the bench's own CPU time over the run not recorded")
    elif others > METHOD["others"]:
        failed.append(f"other work kept {others:.2f} CPUs busy during the run, over {METHOD['others']}")
    for name, impl in ctx.get("implementations", {}).items():
        if impl.get("role") in ("cinch", "rust") and not impl.get("build"):
            failed.append(f"{name}: build profile not recorded")
    return failed


def write(path, ctx, samples, rounds, inputs=None):
    """Write the record to `path`, strict JSON, keys in a fixed order. The context gains
    `during`: the machine's CPU ticks by kind from its making to now, and the load average now."""
    start, own = ctx.pop("stat_start", None), ctx.pop("own_start", None)
    if start is not None:
        end, own_end = stat(), _own()
        ctx["during"] = {"ticks": {k: end[k] - start[k] for k in end if k in start},
                         "ticks_per_second": os.sysconf("SC_CLK_TCK"), "load_avg_end": list(os.getloadavg())}
        if own is not None:
            ctx["during"]["seconds"] = round(own_end[1] - own[1], 3)
            ctx["during"]["own_cpu_seconds"] = round(own_end[0] - own[0], 3)
    record = {"context": ctx, "benchmarks": benchmarks(samples, rounds, inputs)}
    ctx.pop("review", None)
    unmet = method_failures(record)
    ctx["method"] = {"name": METHOD["name"], "unmet": unmet}
    if not unmet:
        ctx["review"] = {"by": f"the portbench integrity review, method {METHOD['name']}", "date": METHOD["reviewed"],
                         "covers": "clock, CPU time, launches as the independent unit, warm-up, steal, place, "
                                   "build parity (portbench/README.md, Integrity)"}
    Path(path).write_text(json.dumps(record, indent=1, allow_nan=False) + "\n")
    return record
