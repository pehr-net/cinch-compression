# cinch-compression

Compression codecs for Cinch, written in Cinch and judged against the Rust crates and Python
packages a program would otherwise call: DEFLATE (with the zlib and gzip framings) first, then
LZ4, Snappy, Zstandard and bzip2, a directory each. **Status: in development; nothing here
is a release.** The table says how far each codec is.

## What works

| Codec | Decompress | Compress | Directory |
| --- | --- | --- | --- |
| DEFLATE, zlib, gzip | passes conformance (18,929 cases); keeps memory when its output grows (below) | not started | deflate/ |
| Zstandard | passes conformance (29,442 cases); not yet timed | the standard library's | zstd/ |
| LZ4, block and frame, both ways | passes conformance (32,924 cases); on upstream's compiler takes 4.2 to 6.7 times lz4_flex's instructions to decompress and 7.1 to 7.5 to compress (`lz4-count`); not yet timed | passes, the same run; not yet timed | lz4/ |
| Snappy, block and framed | passes conformance (22,762 cases); not yet timed | passes, the same run; not yet timed | snappy/ |
| bzip2 | passes conformance (10,299 cases); not yet timed | not started | bzip2/ |

### Shared code

A codec's directory holds what belongs to its format. What a second codec needs goes in
`common/`, one module a subject, and there is one of each:

- `common/bytes`: byte and little-endian reads and writes that are no-ops out of range, and
  I64 shifts.
- `common/match`: the match copy and the literal copy. They need no slack past the output.
- `common/find`: how far two places in a buffer agree, eight bytes at a time, for a compressor's
  match search.
- `common/pieces`: an output made in pieces, joined once, for a format that says a frame's or a
  block's size only as it is read.
- `steps/cases.py`: the conformance runner; `steps/stage3.sh`: the build.

A codec leaves a shared function for one of its own only on a measurement, and says so beside
it. A format that states its output's size, or allows measuring it, allocates once. Reading bits
stays with the codec, because each format's order is its own: DEFLATE reads from the low bit up,
bzip2 from the top bit down, Zstandard backwards from the stream's end, and LZ4 and Snappy read
whole bytes.

A new codec adds its own row to the table above, its own section below, and its own keys in
port.json, upstream.json and upstream-ledger.json, and changes no other codec's.

## Why this port exists, and the triage

Cinch's standard library already has every one of these codecs. The triage (triage/) timed each
against its Rust crate and Python package on four files of the Silesia corpus, both directions:
none is within reach of its competitors, and the standard library's zlib and gzip decoders walk
lists, about 35 times slower than its own raw DEFLATE decoder, which is where Parquet's 374x on
gzip pages comes from. One library's Zstandard frames at level 3 fail libzstd's check
(reduced to Silesia xml bytes 30,986 to 321,778, triage/zstd_reduce.py).

## Tracking upstream

The codecs are where the Cinch Ports practise keeping up with upstream: a port must never lose
ground on speed, fixes or improvements once it has them. Five rules, each with the file that
holds it:

- u1. **Follow a named implementation, not only the specification.** Each module names the
  implementation whose code and techniques it follows, pinned in `upstream.json` with the role
  `ported-from`, and each function names the upstream function it follows, so a change upstream
  lands on a named function here. Zstandard follows libzstd, its reference. LZ4 follows lz4_flex,
  Rust's safe decoder; liblz4, its reference, is the authority on what a frame means. DEFLATE
  decompression follows libdeflate (the fastest whole-buffer decompressor, the shape our API
  has); zlib is the authority on what a stream
  means and how each fault is named (`conformance-suite`, `reference`); zlib-rs and Python's
  zlib are the competitors.
- u2. **Every upstream commit touching a mapped path gets a disposition** in
  `upstream-ledger.json`: `adopted` (with our commit), `not-applicable` (with why) or `pending`
  (with what it waits for). The same ledger holds, under `at_pin`, what the followed
  implementation already has that we do not yet (a technique, a test), so a gap at the pin is
  as visible as a new commit. watch.py lists mapped commits with no entry; the measure is
  "nothing pending past N days", counted from `recorded`.
- u3. **Each entry is classed** `security`, `correctness`, `speed`, `feature` or
  `maintenance`, and work is taken in that order, so a security or correctness fix never waits
  behind a feature.
- u4. **Speed is judged against each competitor's newest stable release**, not against our pin:
  `routes/crates/Cargo.lock` and the Python packages are moved to the newest stable on every
  bench, the record names each version, and an upstream speed-up shows as our ratio slipping.
- u5. **Tests upstream adds become conformance cases here**, named by their source: the
  conformance run reads zlib's test/infcover.c in place at the pin, so moving the pin brings
  any vector zlib adds; libdeflate's test programs are next (pending in the ledger).

### The ledger's format

`upstream-ledger.json` holds one object, `upstreams`, an entry per upstream in upstream.json
that a module follows or a suite comes from:

| Key | What it says |
| --- | --- |
| `since` | the commit the ledger starts from: the first pin, so every commit after it is accounted for |
| `commits` | one entry per upstream commit touching a mapped path, oldest first |
| `at_pin` | what the pinned implementation has that we have not taken yet, or will not |

Each entry:

| Key | What it says |
| --- | --- |
| `commit`, `subject`, `date` | the upstream commit (in `commits`); `id`, a short name (in `at_pin`) |
| `what` | in `at_pin`: the technique or test, in a sentence, with the upstream function |
| `paths` | the upstream paths it touches |
| `ours` | our file and functions it lands on |
| `class` | `security`, `correctness`, `speed`, `feature` or `maintenance` |
| `disposition` | `adopted`, `not-applicable` or `pending` |
| `ours_commit` | for `adopted`: our commit that took it |
| `why` | for `not-applicable`, why; for `pending`, what it waits for |
| `recorded`, `decided` | when it entered the ledger, and when its disposition stopped being `pending` |

## Conformance

The `conformance` step builds deflate/cli and judges it by zlib, through Python's zlib module, in
seven sections (deflate/conformance.py says each in full): zlib's infcover
vectors; every block type, level and strategy in all three framings on corpus slices; every
prefix of small streams; every byte of small streams changed; the output cap, a 64 MiB bomb
included; preset dictionaries; whole files of 10 to 41 MB, past the standard library's stack
ceiling. A refusal must carry zlib's own message for the same fault. The newest run's counts are
in conformance/deflate/result.json.

The `zstd-conformance` step does the same for zstd/cli, judged by libzstd built at its pin, in
nine sections (zstd/conformance.py says each in full): libzstd's own golden files; levels -7 to
22; frames its generator draws at random; prefixes; changed bytes; several frames and skippable
ones; dictionaries; the output cap; whole Silesia files. A refusal must carry libzstd's own
message. The judge is built without libzstd's fast literal loop, which accepts a Huffman stream
with bits left over; its portable loop refuses one, as RFC 8878 requires and as we do.

The `lz4-conformance` step judges lz4/cli by liblz4 and lz4_flex, both built at their pins, in
twelve sections (lz4/conformance.py says each in full): vectors and golden files; blocks and frames
at fast and HC levels; prefixes; changed bytes; joined and skippable frames; dictionaries; the
output cap and content sizes that lie; whole Silesia files. A frame's refusal must carry
liblz4's error name, and a raw block's lz4_flex's message. Where the two differ on a block, we
read as lz4_flex does: one that breaks only the format's end conditions is read, and a match at
distance 0, which liblz4 reads as zeros, is refused. What lz4/compress writes for a block, or for a
frame with the default options, must be lz4_flex's own bytes; a frame with any other options must
carry them in its header and be read back by liblz4 and by us.

For LZ4's six modules, and not the library's xxHash-32, it is proved that every access is in
bounds, that no trap is reachable short of running out of memory, and that every loop ends. Where
the caller gives a size or limit, the decompressed output is within it. That compression
round-trips is tested, not proved. port.json's `proofs` has each claim in full, and what LZ4
leaves out.

The `bzip2-conformance` step does the same for bzip2/cli, judged by libbzip2 and bzip2(1) built at
their pin, in nine sections (bzip2/conformance.py says each in full): bzip2's sample files; levels
1 to 9; streams bzip2 1.0.8 reads and no longer writes, randomised blocks and odd Huffman codes
among them; prefixes; changed bytes; several streams and trailing bytes; streams with one field
wrong and the checksums right; the output cap; whole Silesia files. A refusal must carry
libbzip2's own name for the fault.

Known limit: when inflate grows its output buffer part way through a call, the buffer it
replaces is not freed: on Silesia xml, twenty calls with three growths each peak at 237 MB,
against 14 MB when the output size is known. The fault is in Stage 3's ownership lowering, the
same on both runtimes tried (cinch-patch-series friction 61); `run.py leak` measures it.
Until it is fixed, a caller that knows the output size passes it, and nothing grows:
`zlib-decompress-sized SIZE SRC` for zlib, `inflate-at SRC AT DICT SIZE LIMIT` for raw DEFLATE;
gzip sizes its first member from the trailer (ISIZE) by itself. Conformance runs the CLI in
batches of at most 32 MB of input for the same reason.

### Snappy

The `snappy-conformance` step builds snappy/cli and judges it by libsnappy, through Python
(snappy/conformance.py says each section in full): google/snappy's own test files, its corrupt
ones included; every literal and copy form, each also as the output's last bytes; prefixes;
changed bytes; random streams, good and bad; lengths that lie; the output cap; whole Silesia
files. libsnappy says only that a block is bad, never why, so a refusal agrees with it whatever
its message. google/snappy describes the framing format and ships no code for it, so there the
verdicts are the description's, and python-snappy's stream reader reads what we write.
python-snappy 0.5's CRC-32C crashes on Python 3.14; the driver lends it its own.

The `snappy-guards` step asks what those cases would miss: it takes each check out of the codec
in turn and runs them again. On the compressor before its present form, of 168 such versions, 127 fail a case, 8 compress to correct output
of another size, and 33 pass everything. By reading, most of the 33 change only which error is
reported, repeat another check or choose between two right routes. Three are worth knowing: no
case covers the refusal to compress 4 GiB or more, which takes more memory than the runs have;
none tells an output past the caller's limit from one inside it, which the bounded-output claim
does; and nothing found reaches the framed reader's last check that the chunks filled the output.

Compressed as blocks, the twelve Silesia files come to 98,759,466 bytes, against 101,352,257
from libsnappy. It takes far more work than either library, in both directions. Instructions a
byte of the uncompressed file (callgrind, plain Cinch dd48b4847, `run.py snappy-count`):

| File | Compress: ours | snap | libsnappy | Decompress: ours | snap | libsnappy |
| --- | --- | --- | --- | --- | --- | --- |
| dickens | 135.3 | 13.3 | 13.6 | 72.2 | 8.0 | 19.8 |
| xml | 56.3 | 5.8 | 7.6 | 28.8 | 3.4 | 8.8 |
| x-ray | 7.3 | 1.9 | 3.4 | 2.0 | 1.1 | 2.2 |
| ooffice | 164.0 | 14.0 | 15.3 | 57.1 | 6.1 | 16.5 |

Every library decompresses libsnappy's block. Stating the distance test so
that the checker proves a match stays in its own block's output adds 1.7 to 4.0% to ours.

`compress` returns a `Result`: a block states its length in 32 bits, so a longer input is
refused. A framed stream has no such limit.

The bounds claim is about memory only: it says no access leaves a buffer, not that the output is
correct. Taking out one test of the format at a time leaves programs that still prove it
(element kinds, lengths, the stated size, checksums). What the output holds rests on
conformance, with one exception: `kernel/bounds` proves that a match reads only its own
block's output, since `decode` may be handed a buffer that already holds something else.

Snappy's false programs are written by `python3 proofs/snappy_false.py` from the modules' own
functions, one fault each, and `--check` says when one no longer matches its module.

The framing takes CRC-32C from `prim/simd-ext` rather than the standard library's
`engine/simd/crc32c`: that module imports `prim/atomic`, which Stage 3 at dd48b4847 refuses to
export when it compiles a module at a time.

## Working here

Cinch runs only on the private-runner VMs, through the Cinch Ports kit (cinch-ports, beside this
checkout) and a runner (`CINCH_PORTS_RUNNER`, private-runner's `infra/portrunner.py`):

```bash
python3 ../cinch-ports/run.py --list                       # the steps, and what each writes
python3 ../cinch-ports/run.py fetch                        # corpus, the upstreams at their pins, crates
python3 ../cinch-ports/run.py conformance                  # deflate judged by zlib
python3 ../cinch-ports/run.py zstd-conformance             # zstd judged by libzstd
python3 ../cinch-ports/run.py lz4-conformance              # lz4 judged by liblz4 and lz4_flex
python3 ../cinch-ports/run.py snappy-conformance           # snappy judged by libsnappy
python3 ../cinch-ports/run.py bzip2-conformance            # bzip2 judged by libbzip2
python3 ../cinch-ports/run.py entry -- deflate/probe.cinch FILE
python3 ../cinch-ports/run.py triage --target girdwood     # timing: chatg, in a window
```

`port.json` names the steps; each is a script in `steps/`. cinch-bindings' `project/route`
ships with the tree as a source, so the `crates` and `pypi` routes build. Timing steps run only
on chatg inside a window the hub opens; everything else runs on either VM.

## Layout

- `zstd/`: Zstandard frames, blocks and sequences; the FSE and Huffman tables; the conformance driver.
- `snappy/`: Snappy's block and framing formats, read and written; the conformance driver.
- `bzip2/`: the bzip2 decoder, its Huffman tables and checksum; the conformance driver.
- `deflate/`: inflate, the zlib and gzip framings, CRC-32 and Adler-32, the conformance driver.
- `lz4/`: LZ4 blocks and frames; the conformance driver, and in `judge/` lz4_flex's side of it.
- `common/`: what two codecs share (Shared code, above).
- `triage/`: the standard library's codecs against the competitors, the zstd reducer, records.
- `routes/crates/`: the competitor crates the `crates` route calls, pinned in Cargo.lock.
- `steps/`, `port.json`: the kit's steps for this repository.
- `conformance/PART/result.json`: each part's newest conformance counts, brought back by its step.
- `upstream.json`, `upstream-ledger.json`: the pins, and every upstream change's disposition.

## Licence

Apache-2.0 (LICENSE). What is whose: NOTICE.
