# cinch-compression

Compression codecs for Cinch, written in Cinch and judged against the Rust crates and Python
packages a program would otherwise call: DEFLATE (with the zlib and gzip framings) first, then
LZ4, Snappy, Zstandard, bzip2 and Brotli, a directory each. Every one timed so far is slower than
its Rust crate (Speed, below); Brotli has not been timed. **Status: in development; nothing here
is a release.** The table says how far each codec is.

## Warning: hostile input

**Until this is repaired, don't decompress data from people you don't trust with DEFLATE, zlib,
gzip, Zstandard or Brotli here.** The limit on the output holds, but a small file can still do harm
in spite of it. We found this by reading the code. None of it has been run, and the figures are
calculated.

- a. **When memory runs out, the whole program ends.** Cinch's runtime exits when live memory would
  pass 8 GiB, its default, or when the system refuses more. A Python or Rust program that called
  this library ends with it, and has no error to catch.
- b. **One large Zstandard frame can do that.** A frame that doesn't state its size makes the
  decoder ask for four times the input's size, whatever the limit. About 2 GiB of input reaches the
  8 GiB.
- c. **Many tiny Zstandard frames or gzip members keep a decoder busy.** Each takes new buffers
  sized by all the input still left, so the cost grows with the square of the input's size. 1 MB of
  empty 9-byte Zstandard frames asks for some 220 GB in all, one buffer after another. For gzip the
  limit caps each buffer, but not how many there are.
- d. **Empty DEFLATE blocks cost about 4,700 steps for each input byte**, in all three framings: a
  block of 10 bits builds both decoding tables again.
- e. **A Brotli context map costs about 9,000 steps for each input byte:** some 460 bytes can take 4
  million steps for one byte of output.
- f. **With a dictionary, each Zstandard frame copies the whole dictionary**, however small the
  frame is.

For Snappy, LZ4 and bzip2 we found nothing like this when a limit is given. Always give one: without
it, a decoder may take as much memory as the input claims to need, or could need.

## What works

| Codec | Decompress | Compress | Directory |
| --- | --- | --- | --- |
| DEFLATE, zlib, gzip | passes conformance (21,282 cases) | not started | deflate/ |
| Zstandard | passes conformance (31,380 cases) | the standard library's | zstd/ |
| LZ4, block and frame, both ways | passes conformance (33,105 cases) | passes, the same run | lz4/ |
| Snappy, block and framed | passes conformance (23,074 cases) | passes, the same run | snappy/ |
| bzip2 | passes conformance (10,305 cases) | not started | bzip2/ |
| Brotli | passes conformance (12,224 cases) | not started | brotli/ |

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
as does Brotli, bzip2 from the top bit down, Zstandard backwards from the stream's end, and LZ4
and Snappy read whole bytes.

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

## What is proved, and what is tested

Cinch's checker proves claims about each codec every time `run.py prove` runs. port.json's
`proofs` holds every claim in full, with what each codec leaves out and why;
proofs/result.json holds the newest run, and whether each deliberately false version of a claim
was refused.

| Codec | Every access in bounds, no trap, every loop ends | Output within the limit given | Also |
| --- | --- | --- | --- |
| DEFLATE | proved | proved, for the calls that take a limit | no match reads before the output's start or past the bytes written so far; CRC-32's table step and Adler-32's eight-byte step equal their definitions; what a length or distance symbol stands for equals RFC 1951's tables |
| LZ4 | proved, except in the standard library's xxHash-32 | proved | no match reads before the output its block may read |
| Snappy | proved | proved | every match stays in its own block's output |
| bzip2 | proved | proved | every index read from the file is in bounds |
| Zstandard | proved, except in the standard library's xxHash-64 | proved | |
| Brotli | proved | proved | |

- a. **Out of memory is outside every claim.**
- b. **The claims are about memory, not about the output being correct.** A decoder that wrote the
  wrong bytes, in bounds, would still prove them. What the output holds rests on conformance.
- c. **That compression round-trips is tested, not proved**, for LZ4 and Snappy. Proved for Snappy:
  each form of copy its compressor writes reads back as the length and distance it was made from,
  and no match ends past the input (`snappy:parser/round-trip`).
- d. **No codec does input or output**: no exported function has an effect in its type. That check trusts `prim/simd-ext`, the standard library's CRC-32C
  instructions, which Snappy's framing calls.

Snappy's false programs are written by `python3 proofs/snappy_false.py` from the modules' own
functions, one fault each. The `test` step runs it with `--check`, which fails when one no longer matches
its module. `--twins DIR` writes each without its fault, and those must build.

## Conformance

The `conformance` step builds deflate/cli and judges it by zlib, through Python's zlib module, in
nine sections (deflate/conformance.py says each in full): zlib's infcover
vectors; every block type, level and strategy in all three framings on corpus slices; every
prefix of small streams; every byte of small streams changed; the output cap, a 64 MiB bomb
included; preset dictionaries; whole files of 10 to 41 MB, past the standard library's stack
ceiling; streams made by hand that each need one check of the decoder; and matches written by
hand, every distance code at its least and greatest distance, reaching the output's first byte
and one byte before it. A refusal must carry zlib's own message for the same fault. The newest
run's counts are in conformance/deflate/result.json.

Zstandard, Snappy and bzip2 are each judged by the library the port follows (upstream.json,
`ported-from`), so no judge of theirs is independent of it: a fault taken over from that library
would pass. DEFLATE follows libdeflate and is judged by zlib.

The `zstd-conformance` step does the same for zstd/cli, judged by libzstd built at its pin, in
ten sections (zstd/conformance.py says each in full): libzstd's own golden files; levels -7 to
22; frames its generator draws at random; prefixes; changed bytes; several frames and skippable
ones; dictionaries; the output cap; whole Silesia files; and matches written by hand, their offsets
fresh and repeated, reaching the output's first byte and one byte before it. A refusal must
carry libzstd's own message. The judge is built without libzstd's fast literal loop, which accepts a Huffman stream
with bits left over; its portable loop refuses one, as RFC 8878 requires and as we do.

The `lz4-conformance` step judges lz4/cli by liblz4 and lz4_flex, both built at their pins, in
thirteen sections (lz4/conformance.py says each in full): vectors and golden files; blocks and frames
at fast and HC levels; prefixes; changed bytes; joined and skippable frames; dictionaries; the
output cap and content sizes that lie; short frames that claim large blocks, read in a small address
space; whole Silesia files. A frame's refusal must carry
liblz4's error name, and a raw block's lz4_flex's message. Where the two differ on a block, we
read as lz4_flex does: one that breaks only the format's end conditions is read, and a match at
distance 0, which liblz4 reads as zeros, is refused. What lz4/compress writes for a block, or for a
frame with the default options, must be lz4_flex's own bytes, matches at 65,535 and 65,536 back among them; a frame with any other options must
carry them in its header and be read back by liblz4 and by us.

The `bzip2-conformance` step does the same for bzip2/cli, judged by libbzip2 and bzip2(1) built at
their pin, in nine sections (bzip2/conformance.py says each in full): bzip2's sample files; levels
1 to 9; streams bzip2 1.0.8 reads and no longer writes, randomised blocks and odd Huffman codes
among them; prefixes; changed bytes; several streams and trailing bytes; streams with one field
wrong and the checksums right; the output cap; whole Silesia files. A refusal must carry
libbzip2's own name for the fault.

The `brotli-conformance` step judges brotli/cli by two decoders that share no code, google/brotli's
and Mark Adler's yeast, both built at their pins, in eight sections (brotli/conformance.py says
each in full): both projects' test files; streams from google's encoder at every quality; 1,500
streams written at random to use what encoders seldom do; every word of the dictionary and every
transform; prefixes; changed bytes; trailing bytes; the output cap. A refusal must carry
google/brotli's own name for the fault, and the run fails if any of those names was never reached,
one apart: it takes a stream past 20 MB. Bytes after the stream are refused here; google/brotli's
one-call function returns the output and says nothing of them. Two rules are google/brotli's and the
RFC's alone to judge: yeast takes a simple prefix code that lists a symbol twice, and a distance of
zero, where RFC 7932 (sections 3.4 and 4) has a decoder reject the stream. yeast is built here with one
assertion corrected, which stopped it on a valid code that uses all 704 insert-and-copy symbols.

**Brotli's memory beside the output.** Every call makes about 50 KB of working memory, however short
the stream. The decoding tables come on top: 4,320 bytes for each prefix code the stream declares, kept
for the largest block of the stream and used again. A stream may declare 768, so the most is
3.4 MB in all, or 6.7 MB for a moment when a block with more codes takes over from one with
nearly as many. A caller of many small streams pays the 50 KB each time. These are sums from the
buffers' sizes in the code, not measurements.

### Snappy

The `snappy-conformance` step builds snappy/cli and judges it by libsnappy, through Python
(snappy/conformance.py says each section in full): google/snappy's own test files, its corrupt
ones included; every literal and copy form, each also as the output's last bytes; prefixes;
changed bytes; random streams, good and bad; lengths that lie; the output cap; whole Silesia
files. libsnappy says only that a block is bad, never why, so a refusal agrees with it whatever
its message. google/snappy describes the framing format and ships no code for it, so there the
verdicts are the description's, and python-snappy's stream reader reads what we write.
The Rust crate `snap`, which the speed table compares with, is a port of google/snappy too, so it is
no independent judge of our Snappy either.

The `snappy-guards` step asks what those cases would miss: it takes each check out of the codec
in turn and runs them again. Of the 192 such versions that Stage 3 accepts, 142 fail a case, 9
compress to correct output of another size, and 41 pass everything. By reading, most of the 41
change only which error is reported, repeat another check or choose between two right routes.
Three are worth knowing: no
case covers the refusal to compress 4 GiB or more, which takes more memory than the runs have;
none tells an output past the caller's limit from one inside it, which the bounded-output claim
does; and nothing found reaches the framed reader's last check that the chunks filled the output.

The compressor's own possible mistakes, seventeen of them, are planted one at a time from
snappy/mistakes.json and put to the same cases. "Proved" means the program with the mistake does
not build.

| Mistake | What catches it |
| --- | --- |
| The 16-byte literal store runs past the end of the output | proved (`snappy:parser/bounds`): without its test it does not build |
| That store is used for a literal of more than 16 bytes | round trips through libsnappy |
| A match's length runs past the input's end | proved (`snappy:parser/round-trip`): the length is held to the input, and without that test it does not build; a longer search let run past the end is cut back by it |
| A match's length is one byte too long | proved in the first eight bytes: it could pass the input's end |
| The one-byte copy form is used past 11 bytes, or 2,048 bytes back; the two-byte form past 64 bytes | proved (`snappy:parser/round-trip`): each form's type states what it holds, so it does not build |
| A table position lies past the table's last word, or off a word | proved for memory (`load4` and `store4` take the limit in their type and test it); the output is still right, and only its size changes |
| A match 65,536 bytes back or more, or at or after its own position | proved (`snappy:parser/round-trip`): the copy forms ask for a distance under 65,536 and not below 0, so without either test it does not build |
| A match on bytes that differ | round trips |
| A match before the block's start | nothing, and by reading it cannot be: a table entry is unsigned and counted from the start |
| A match across a 64 KiB fragment | not a mistake: a copy may reach 65,535 bytes back whatever fragment it starts in. Taken while the search takes long steps, it costs time, not a wrong byte, and no case here tells the difference |

Round trips are tests, not proofs: no claim says that what the compressor writes decompresses to
its input.

`compress` returns a `Result`: a block states its length in 32 bits, so a longer input is
refused. A framed stream has no such limit.

## Speed

**Preliminary.** Five codecs were timed against their Rust crates and Python packages in one
process, on three whole Silesia files (dickens, xml and x-ray), on an idle 12-core machine on
2026-12-25: ten launches, Cinch as upstream ships it (dd48b4847, `--opt 2`), the port at
8cdaf6d. The record is `bench/results/2026-12-25T1326-chatg.json`. Brotli is not in it.

**Every codec is slower than every library it was timed against, on every file.** How many times
as long ours takes, from the best file to the worst:

| Codec | Direction | Rust crate | Python package |
| --- | --- | --- | --- |
| DEFLATE in zlib framing | decompress | flate2: 5.3 to 6.4 | zlib: 4.0 to 4.9 |
| DEFLATE in gzip framing | decompress | flate2: 8.7 to 13.8 | gzip: 6.6 to 10.6 |
| LZ4, one block | decompress | lz4_flex: 2.1 to 3.9 | lz4: 1.8 to 4.2 |
| LZ4, one block | compress | lz4_flex: 4.2 to 9.0 | lz4: 4.3 to 5.6 |
| Snappy, one block | decompress | snap: 1.5 to 5.2 | python-snappy: 1.5 to 3.7 |
| Snappy, one block | compress | snap: 3.4 to 3.9 | python-snappy: 3.9 to 4.2 |
| Zstandard, a level 3 frame | decompress | ruzstd, also hashing its output (a, below): 2.4 to 3.7 | compression.zstd: 8.2 to 11.5 |
| bzip2 | decompress | bzip2: 3.2 to 4.6 | bz2: 2.6 to 3.7 |

libzstd in C, through the zstd crate, is 11.3 to 15.5 times as fast as our Zstandard. gzip framing
costs us more than zlib framing on the same data (193 ms against 118 on dickens), and flate2
and Python nothing. The framings differ in their checksum, CRC-32 against Adler-32.

**What each side checks while the clock runs** (`bench/checks.json`, read in each library's source).
DEFLATE, Snappy and bzip2 are alike on every side: zlib streams' Adler-32, gzip's CRC-32 and
length, and bzip2's two CRCs are computed and compared by all, and a raw Snappy block has no
checksum. Two are not alike:

- a. **Zstandard.** The frames timed carry no checksum, so nobody compares one. ruzstd's default
  build, which was timed, hashes its whole output all the same and compares the hash with nothing,
  so its time is longer than it need be and our ratio to it better than it should be, by an amount
  not measured. The next record times ruzstd without that hash. Nor does ruzstd compare the output
  with the length its frame states, which the others do, once a frame.
- b. **LZ4.** Python's lz4 does not refuse a match at distance 0, which we and lz4_flex do: one test
  a match, which a reader that keeps the format's rule cannot leave out.

A raw LZ4 or Snappy block has no checksum to write, so no compressor here computes one. Nobody was given
an output limit below the file's own size: ours stop by default at 2 GiB for bzip2 and 4 GiB for Snappy.

<!-- portbench:begin -->
<!-- DO NOT CHANGE - Autogenerated by portbench render.py. Edit the records in bench/results/ (by a bench run) instead. -->

2026-12-25 on chatg: chatg, 12 cores (Intel(R) Core(TM) Ultra X7 358H, microcode 0x11a), a KVM guest on girdwood, kernel 7.0.0-56-generic, load 0.6, 1.2, 3.4 at the start; Cinch Stage 3 at upstream `dd48b4847` (2026-12-24), unpatched; `--opt 2`, LTO thin. Milliseconds, the median of 10 launches' medians, each over 10 rounds after a warm-up; the chart shows every round and each median's 95% interval. Every implementation gave the same answer. The full report, with every run so far: [bench/report/](bench/report/README.md).

![cinch-compression against bzip2 and flate2 and lz4_flex and ruzstd and snap: from 1.5x slower (snappy/decompress/x-ray) to 14x slower (deflate/gzip/xml) (time per call, lower is faster): compress and decompress whole Silesia files · compression/compare/2026-12-25T1326-chatg](bench/report/2026-12-25T1326-chatg.svg)

Each round is a faint dot and each median a large one with its 95% interval; the axis is logarithmic.

**compress and decompress whole Silesia files, `compression/compare/2026-12-25T1326-chatg`: time per call in milliseconds, and Cinch's time over each other's.** Cinch is faster than flate2 in 0 of 6 cases and slower in 6; faster than lz4_flex in 0 of 6 cases and slower in 6; faster than snap in 0 of 6 cases and slower in 6; faster than ruzstd in 0 of 3 cases and slower in 3; faster than bzip2 in 0 of 3 cases and slower in 3; faster than zstd-c in 0 of 3 cases and slower in 3; faster than zlib in 0 of 3 cases and slower in 3; faster than gzip in 0 of 3 cases and slower in 3; faster than lz4 in 0 of 6 cases and slower in 6; faster than python-snappy in 0 of 6 cases and slower in 6; faster than compression.zstd in 0 of 3 cases and slower in 3; faster than bz2 in 0 of 3 cases and slower in 3. A time is the median of 10 launches' medians, each over 10 rounds; a ratio is each launch's median of its rounds paired, then the median over launches, and below 1 Cinch is faster.

| case: what it times | cinch-compression, ms per call | flate2, ms per call | Cinch / flate2, time ratio, below 1 = Cinch faster | lz4_flex, ms per call | Cinch / lz4_flex, time ratio, below 1 = Cinch faster | snap, ms per call | Cinch / snap, time ratio, below 1 = Cinch faster | ruzstd, ms per call | Cinch / ruzstd, time ratio, below 1 = Cinch faster | bzip2, ms per call | Cinch / bzip2, time ratio, below 1 = Cinch faster | zstd-c, ms per call | Cinch / zstd-c, time ratio, below 1 = Cinch faster | zlib, ms per call | Cinch / zlib, time ratio, below 1 = Cinch faster | gzip, ms per call | Cinch / gzip, time ratio, below 1 = Cinch faster | lz4, ms per call | Cinch / lz4, time ratio, below 1 = Cinch faster | python-snappy, ms per call | Cinch / python-snappy, time ratio, below 1 = Cinch faster | compression.zstd, ms per call | Cinch / compression.zstd, time ratio, below 1 = Cinch faster | bz2, ms per call | Cinch / bz2, time ratio, below 1 = Cinch faster |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| decompress 10 MB of English text from a zlib stream (deflate/decompress/dickens) | 118 | 21.0 | 5.63 |  |  |  |  |  |  |  |  |  |  | 29.8 | 3.97 |  |  |  |  |  |  |  |  |  |  |
| decompress 10 MB of English text from a gzip file (deflate/gzip/dickens) | 193 | 20.1 | 9.57 |  |  |  |  |  |  |  |  |  |  |  |  | 29.1 | 6.62 |  |  |  |  |  |  |  |  |
| decompress 10 MB of English text from one LZ4 block (lz4/decompress/dickens) | 10.5 |  |  | 2.74 | 3.85 |  |  |  |  |  |  |  |  |  |  |  |  | 2.52 | 4.17 |  |  |  |  |  |  |
| compress 10 MB of English text into one LZ4 block (lz4/compress/dickens) | 110 |  |  | 19.8 | 5.55 |  |  |  |  |  |  |  |  |  |  |  |  | 20.6 | 5.34 |  |  |  |  |  |  |
| decompress 10 MB of English text from one Snappy block (snappy/decompress/dickens) | 39.2 |  |  |  |  | 7.52 | 5.22 |  |  |  |  |  |  |  |  |  |  |  |  | 10.7 | 3.68 |  |  |  |  |
| compress 10 MB of English text into one Snappy block (snappy/compress/dickens) | 81.0 |  |  |  |  | 22.0 | 3.68 |  |  |  |  |  |  |  |  |  |  |  |  | 20.7 | 3.92 |  |  |  |  |
| decompress 10 MB of English text from a Zstandard level 3 frame (zstd/decompress/dickens) | 91.6 |  |  |  |  |  |  | 24.5 | 3.74 |  |  | 5.93 | 15.5 |  |  |  |  |  |  |  |  | 7.98 | 11.5 |  |  |
| decompress 10 MB of English text from a bzip2 file (bzip2/decompress/dickens) | 599 |  |  |  |  |  |  |  |  | 189 | 3.18 |  |  |  |  |  |  |  |  |  |  |  |  | 232 | 2.59 |
| decompress 5 MB of XML from a zlib stream (deflate/decompress/xml) | 28.6 | 5.44 | 5.25 |  |  |  |  |  |  |  |  |  |  | 6.78 | 4.20 |  |  |  |  |  |  |  |  |  |  |
| decompress 5 MB of XML from a gzip file (deflate/gzip/xml) | 67.6 | 4.91 | 13.8 |  |  |  |  |  |  |  |  |  |  |  |  | 6.35 | 10.6 |  |  |  |  |  |  |  |  |
| decompress 5 MB of XML from one LZ4 block (lz4/decompress/xml) | 5.13 |  |  | 1.42 | 3.62 |  |  |  |  |  |  |  |  |  |  |  |  | 1.26 | 4.08 |  |  |  |  |  |  |
| compress 5 MB of XML into one LZ4 block (lz4/compress/xml) | 22.4 |  |  | 5.38 | 4.15 |  |  |  |  |  |  |  |  |  |  |  |  | 5.18 | 4.33 |  |  |  |  |  |  |
| decompress 5 MB of XML from one Snappy block (snappy/decompress/xml) | 8.31 |  |  |  |  | 2.11 | 3.91 |  |  |  |  |  |  |  |  |  |  |  |  | 2.22 | 3.73 |  |  |  |  |
| compress 5 MB of XML into one Snappy block (snappy/compress/xml) | 17.9 |  |  |  |  | 5.24 | 3.41 |  |  |  |  |  |  |  |  |  |  |  |  | 4.58 | 3.90 |  |  |  |  |
| decompress 5 MB of XML from a Zstandard level 3 frame (zstd/decompress/xml) | 19.6 |  |  |  |  |  |  | 6.85 | 2.87 |  |  | 1.74 | 11.3 |  |  |  |  |  |  |  |  | 2.37 | 8.24 |  |  |
| decompress 5 MB of XML from a bzip2 file (bzip2/decompress/xml) | 210 |  |  |  |  |  |  |  |  | 54.9 | 3.83 |  |  |  |  |  |  |  |  |  |  |  |  | 63.2 | 3.33 |
| decompress an 8 MB medical image from a zlib stream (deflate/decompress/x-ray) | 174 | 27.3 | 6.38 |  |  |  |  |  |  |  |  |  |  | 35.3 | 4.93 |  |  |  |  |  |  |  |  |  |  |
| decompress an 8 MB medical image from a gzip file (deflate/gzip/x-ray) | 230 | 26.4 | 8.72 |  |  |  |  |  |  |  |  |  |  |  |  | 35.1 | 6.55 |  |  |  |  |  |  |  |  |
| decompress an 8 MB medical image from one LZ4 block (lz4/decompress/x-ray) | 2.31 |  |  | 1.11 | 2.08 |  |  |  |  |  |  |  |  |  |  |  |  | 1.28 | 1.81 |  |  |  |  |  |  |
| compress an 8 MB medical image into one LZ4 block (lz4/compress/x-ray) | 23.1 |  |  | 2.57 | 8.99 |  |  |  |  |  |  |  |  |  |  |  |  | 4.13 | 5.62 |  |  |  |  |  |  |
| decompress an 8 MB medical image from one Snappy block (snappy/decompress/x-ray) | 1.11 |  |  |  |  | 0.747 | 1.49 |  |  |  |  |  |  |  |  |  |  |  |  | 0.732 | 1.52 |  |  |  |  |
| compress an 8 MB medical image into one Snappy block (snappy/compress/x-ray) | 4.23 |  |  |  |  | 1.08 | 3.92 |  |  |  |  |  |  |  |  |  |  |  |  | 1.01 | 4.20 |  |  |  |  |
| decompress an 8 MB medical image from a Zstandard level 3 frame (zstd/decompress/x-ray) | 81.6 |  |  |  |  |  |  | 34.1 | 2.40 |  |  | 6.82 | 12.0 |  |  |  |  |  |  |  |  | 8.04 | 10.2 |  |  |
| decompress an 8 MB medical image from a bzip2 file (bzip2/decompress/x-ray) | 790 |  |  |  |  |  |  |  |  | 173 | 4.56 |  |  |  |  |  |  |  |  |  |  |  |  | 213 | 3.72 |

Every difference is significant at p < 0.05 (Wilcoxon's signed-rank test on the paired ratios, and the 95% interval lies beyond 1 by more than 5%, the spread between separate runs).

Not like for like: in lz4/decompress/dickens, Cinch checks zero offset, which lz4 does not; in lz4/decompress/x-ray, Cinch checks zero offset, which lz4 does not; in lz4/decompress/xml, Cinch checks zero offset, which lz4 does not; in zstd/decompress/dickens, Cinch checks stated output length, which ruzstd does not; in zstd/decompress/x-ray, Cinch checks stated output length, which ruzstd does not; in zstd/decompress/xml, Cinch checks stated output length, which ruzstd does not.

What each checks of its input:

- `deflate/decompress/`, cinch-compression: lengths, offsets, Adler-32 (read in the source, cinch-compression at 8cdaf6d, deflate/inflate.cinch and deflate/zlib.cinch, zlib-at)
- `deflate/decompress/`, flate2: lengths, offsets, Adler-32 (read in the source, flate2 1.1.11, ffi/zlib_rs.rs, and zlib-rs 0.6.10, inflate.rs, Mode::Check)
- `deflate/decompress/`, zlib: lengths, offsets, Adler-32 (read in the source, Python 3.14.4, zlibmodule.c, and zlib 1.3.1, inflate.c, case CHECK; a changed Adler-32 is refused)
- `deflate/gzip/`, cinch-compression: lengths, offsets, CRC-32, stated output length (read in the source, cinch-compression at 8cdaf6d, deflate/inflate.cinch and deflate/gzip.cinch, members)
- `deflate/gzip/`, flate2: lengths, offsets, CRC-32, stated output length (read in the source, flate2 1.1.11, gz/bufread.rs, GzDecoder's read, and zlib-rs 0.6.10, inflate.rs)
- `deflate/gzip/`, gzip: lengths, offsets, CRC-32, stated output length (read in the source, Python 3.14.4, gzip.py, decompress, and zlib 1.3.1, inflate.c; a changed CRC-32 or length is refused)
- `lz4/decompress/`, cinch-compression: lengths, offsets, zero offset (read in the source, cinch-compression at 8cdaf6d, lz4/block.cinch, sequences)
- `lz4/decompress/`, lz4_flex: lengths, offsets, zero offset (read in the source, lz4_flex 0.14.2, block/decompress_safe.rs, decompress_internal)
- `lz4/decompress/`, lz4: lengths, offsets (read in the source, python-lz4 4.4.5, block/_block.c, and liblz4 1.10.0, lz4.c, LZ4_decompress_generic; a match at offset 0 is read as zeros)
- `lz4/compress/`, cinch-compression: nothing (read in the source, cinch-compression at 8cdaf6d, lz4/compress.cinch: a raw block, no checksum computed)
- `lz4/compress/`, lz4_flex: nothing (read in the source, lz4_flex 0.14.2, block/compress.rs: a raw block, no checksum computed)
- `lz4/compress/`, lz4: nothing (read in the source, liblz4 1.11.1, lz4.c (the run linked 1.10.0): a raw block, no checksum computed)
- `snappy/decompress/`, cinch-compression: lengths, offsets, zero offset, stated output length (read in the source, cinch-compression at 8cdaf6d, snappy/block.cinch, decompress-limit)
- `snappy/decompress/`, snap: lengths, offsets, zero offset, stated output length (read in the source, snap 1.1.2, decompress.rs, Decompress::decompress and read_copy)
- `snappy/decompress/`, python-snappy: lengths, offsets, zero offset, stated output length (read in the source, python-snappy 0.5.3, snappymodule.cc, and libsnappy 1.2.2, snappy.cc, RawUncompress; a changed length, and an offset of 0 or past the start, are refused)
- `snappy/compress/`, cinch-compression: nothing (read in the source, cinch-compression at 8cdaf6d, snappy/compress.cinch: a raw block, no checksum computed)
- `snappy/compress/`, snap: nothing (read in the source, snap 1.1.2, compress.rs: a raw block, no checksum computed)
- `snappy/compress/`, python-snappy: nothing (read in the source, python-snappy 0.5.3, snappymodule.cc, and libsnappy 1.2.2, snappy.cc: a raw block, no checksum computed)
- `zstd/decompress/`, cinch-compression: lengths, offsets, stated output length (read in the source, cinch-compression at 8cdaf6d, zstd/decompress.cinch, frame; the frames timed carry no checksum, which it would compare)
- `zstd/decompress/`, ruzstd: lengths, offsets (read in the source, ruzstd 0.9.1, decoding/frame_decoder.rs and decode_buffer.rs; it never compares a frame's checksum or stated length)
- `zstd/decompress/`, zstd-c: lengths, offsets, stated output length (read in the source, zstd 0.14.6 over libzstd 1.6.0, zstd_decompress.c, ZSTD_decompressFrame; the frames timed carry no checksum, which it would compare)
- `zstd/decompress/`, compression.zstd: lengths, offsets, stated output length (read in the source, Python 3.14.4, _zstd/decompressor.c, and libzstd 1.5.7, zstd_decompress.c; the frames timed carry no checksum, which it would compare)
- `bzip2/decompress/`, cinch-compression: lengths, block CRC-32, file CRC-32 (read in the source, cinch-compression at 8cdaf6d, bzip2/decompress.cinch, finish and blocks)
- `bzip2/decompress/`, bzip2: lengths, block CRC-32, file CRC-32 (read in the source, bzip2 0.6.1, mem.rs, and libbz2-rs-sys 0.2.8, bzlib.rs, BZ2_bzDecompressHelp)
- `bzip2/decompress/`, bz2: lengths, block CRC-32, file CRC-32 (read in the source, Python 3.14.4, _bz2module.c, and libbzip2 1.0.8, bzlib.c, BZ2_bzDecompress; either CRC changed is refused)
<!-- portbench:end -->

The rest of this section counts instructions, with callgrind and the same compiler. A count says
how much work a codec does, not how long it takes: it leaves out memory and how many instructions
the processor runs at once.

**Every codec takes more instructions than its Rust crate**, by the counts there are. DEFLATE,
bzip2 and Brotli have not been counted beside a crate.

| Codec | Against | Decompress | Compress |
| --- | --- | --- | --- |
| LZ4, one block | lz4_flex | 4.2 to 6.7 times as many | 7.1 to 7.5 |
| Snappy, one block | snap | 1.8 to 9.4 | 3.9 to 11.7 |
| Zstandard, a level 3 frame | ruzstd | 2.5 to 2.8 | no compressor here |
| DEFLATE, bzip2, Brotli | | not counted | no compressor here |

Zstandard, millions of instructions for one decompression:

| File | Ours | ruzstd | libzstd |
| --- | --- | --- | --- |
| xml | 320 | 116 | 27 |
| ooffice | 982 | 379 | 76 |
| dickens | 1,503 | 566 | 139 |
| x-ray | 1,538 | 623 | 124 |

Snappy, instructions a byte of the uncompressed file (`run.py snappy-count`):

| File | Compress: ours | snap | libsnappy | Decompress: ours | snap | libsnappy |
| --- | --- | --- | --- | --- | --- | --- |
| dickens | 136.7 | 13.3 | 13.6 | 72.2 | 8.0 | 19.8 |
| xml | 56.9 | 5.8 | 7.6 | 28.8 | 3.4 | 8.8 |
| x-ray | 7.3 | 1.9 | 3.4 | 2.0 | 1.1 | 2.2 |
| ooffice | 164.3 | 14.0 | 15.3 | 57.1 | 6.1 | 16.5 |

Every library decompresses libsnappy's block. Snappy's proof that a match stays in its own
block's output costs 1.7 to 4.0% of its decompression. Its proof that a copy reads back as the
length and distance it was made from, and that no match passes the input's end, costs 0.2 to 1.1%
of compression on the three files of text and code, and nothing measurable on x-ray. It buys what
tests give only at the values they try: a copy form used past what it holds writes wrong output, and the
suite before the edge cases passed the 2,048-byte one. Compressed as blocks, the twelve Silesia
files come to 98,759,466 bytes, against 101,352,257 from libsnappy. LZ4's figures, file by file,
are what `run.py lz4-count` prints.

Much of the gap is Cinch's own: a program's modules call the library's arithmetic out of line
(friction 21). Two patches proposed in the Cinch Patch Series remove part of it. For a whole
program on xml, 0011 alone takes 33 to 60% fewer instructions, depending on the codec, and both
together 39 to 82% (sources at 351fb11, 0074 in its first form). The figures above are without
them.

With both patches Zstandard takes fewer instructions than ruzstd, in millions for one
decompression, measured as in the table above (0074 in its first form):

| File | Ours, 0011 and 0074 | ruzstd | libzstd |
| --- | --- | --- | --- |
| xml | 108 | 116 | 27 |
| ooffice | 327 | 379 | 76 |
| dickens | 440 | 566 | 139 |
| x-ray | 493 | 623 | 124 |

## Working here

Every step runs through the Cinch Ports kit's `run.py` (cinch-ports, beside this checkout) and a
runner of your own (`CINCH_PORTS_RUNNER`; the kit's README, "Runners"). The maintainers' tooling
supplies theirs, and names the MACHINE below:

```bash
python3 ../cinch-ports/run.py --list                       # the steps, and what each writes
python3 ../cinch-ports/run.py fetch                        # corpus, the upstreams at their pins, crates
python3 ../cinch-ports/run.py test                         # the test suite, built by the compiler users install
python3 ../cinch-ports/run.py prove                        # every claim, and its false versions
python3 ../cinch-ports/run.py conformance                  # deflate judged by zlib
python3 ../cinch-ports/run.py zstd-conformance             # zstd judged by libzstd
python3 ../cinch-ports/run.py lz4-conformance              # lz4 judged by liblz4 and lz4_flex
python3 ../cinch-ports/run.py snappy-conformance           # snappy judged by libsnappy
python3 ../cinch-ports/run.py bzip2-conformance            # bzip2 judged by libbzip2
python3 ../cinch-ports/run.py brotli-conformance           # brotli judged by google/brotli and yeast
python3 ../cinch-ports/run.py all-conformance              # all but brotli-conformance, and the test suite, as one job
python3 ../cinch-ports/run.py entry -- deflate/probe.cinch FILE
python3 ../cinch-ports/run.py compare --target MACHINE     # timing: the five codecs beside their Rust crates and Python packages, about 10 minutes
python3 ../cinch-ports/run.py triage --target MACHINE      # timing: the standard library's codecs beside the same
```

`port.json` names the steps; each is a script in `steps/`. cinch-bindings' `project/route`
ships with the tree as a source, so the `crates` and `pypi` routes build. A timing counts only
from a machine that runs nothing else meanwhile; every other step runs on any machine.

## Friction met

What Cinch made harder than its materials promise, by its number in the Cinch Patch Series'
friction log (cinch-patch-series, `friction.md`), and what we do about it here.

| Number | What we met | Here |
| --- | --- | --- |
| 21 | the library's arithmetic is called out of line from a program's modules | patch 0011; nothing in our code replaces it (Speed) |
| 23 | a guard that compares positions as `Nat` costs several times the access it guards | loops take their limit as an argument, found once (common/bytes `last4`, `last8`, `last16`) |
| 42 | the standard library's decompressors are many times slower than the crates | this port |
| 43 | a buffer handed to a function is counted up and down | a hot loop makes its own loads and short copies (zstd/decompress `sequences`, lz4/block `sequences`) |
| 49 | the standard library's Zstandard compressor writes frames libzstd refuses | `zstd-reduce` finds the smallest; Zstandard compression is not ported yet |
| 50 | the standard library's zlib inflater exhausts the stack on large input | deflate/; conformance includes whole files past that size |
| 61 | a buffer replaced part way through a loop was never freed | fixed upstream (c64a11ac4); `run.py leak` measures it |
| 66 | what a decode table holds cannot be stated in a type | DEFLATE's loops end by a measure over input and output left instead |
| 83 | an interface does not say which `Bytes` a function writes into | said in port.json, `effects/bounded-writes` |
| 89 | no tactic proves a sum of three wrapping additions regrouped | Adler-32's step is proved from smaller lemmas instead (proofs/deflate-checksums.cinch) |
| 94 | a store in a loop checks the buffer's header again each time | none |
| 111 | Stage 3 refuses to export `prim/atomic` when it compiles a module by itself | snappy/frame takes CRC-32C from `prim/simd-ext`, not the standard library's `engine/simd/crc32c` |

The seed compiler does not build this library, so the suite runs on Stage 3 alone, the compiler
users install. The seed refuses measures that Stage 3 proves, in modules every codec shares: a step
of 16 bytes in `copy-wide` (common/match), of 8 in `match-end` (common/find). Meeting it would put
another test in each hot loop.

## Layout

- `main.cinch`: the test suite: short streams through every codec.
- `proofs/`: each codec's check program, its false versions, and the newest result.
- `zstd/`: Zstandard frames, blocks and sequences; the FSE and Huffman tables; the conformance driver.
- `snappy/`: Snappy's block and framing formats, read and written; the conformance driver.
- `bzip2/`: the bzip2 decoder, its Huffman tables and checksum; the conformance driver.
- `brotli/`: the Brotli decoder, its prefix codes, dictionary words and constant tables;
  `tables.py`, which writes the last from the pinned dictionary; the conformance driver.
- `deflate/`: inflate, the zlib and gzip framings, CRC-32 and Adler-32, the conformance driver.
- `lz4/`: LZ4 blocks and frames; the conformance driver, and in `judge/` lz4_flex's side of it.
- `common/`: what two codecs share (Shared code, above).
- `compare.cinch`, `bench/`, `steps/compare.sh`: this repository's codecs against the competitors in one process, and the records.
- `triage/`: the standard library's codecs against the competitors, the zstd reducer, records.
- `routes/crates/`: the competitor crates the `crates` route calls, pinned in Cargo.lock.
- `steps/`, `port.json`: the kit's steps for this repository.
- `conformance/PART/result.json`: each part's newest conformance counts, brought back by its step.
- `upstream.json`, `upstream-ledger.json`: the pins, and every upstream change's disposition.

## Licence

Our own work is Apache-2.0 (LICENSE). Each codec also follows another project's source, and keeps
that project's terms. NOTICE says who holds what, and the texts are beside the code:

| Codec | Follows | Licence |
| --- | --- | --- |
| DEFLATE, zlib, gzip | libdeflate; zlib for faults and their messages | MIT (deflate/LICENSE.libdeflate); Zlib (deflate/LICENSE.zlib) |
| Zstandard | zstd | BSD-3-Clause (zstd/LICENSE.zstd) |
| LZ4 | lz4_flex; liblz4 for frames | MIT (lz4/LICENSE.lz4_flex); BSD-2-Clause (lz4/LICENSE.lz4) |
| Snappy | libsnappy | BSD-3-Clause (snappy/LICENSE.snappy) |
| bzip2 | bzip2 | bzip2-1.0.6 (bzip2/LICENSE.bzip2) |

## Feature coverage: deflate

<!-- coverage:begin deflate -->
Counted by function, against the Rust crate flate2 1.1.11, and Python 3.14's zlib and gzip where they have more: 62 public functions, of which 61 are planned here.

| | of all functions | of the planned ones |
|---|---|---|
| Code | 11% (7 of 62) | 11% (7 of 61) |
| Tests | 11% (7 of 62) | 11% (7 of 61) |
| Proved in bounds | 11% (7 of 62) | 11% (7 of 61) |
| Proved never to trap | 11% (7 of 62) | 11% (7 of 61) |
| Proved to end | 11% (7 of 62) | 11% (7 of 61) |
| Proved right | 0% (0 of 62) | 0% (0 of 61) |

Code: we have it, for a program in Cinch; what Rust and Python can call is said elsewhere on this page. Tests: its answers were compared with the reference or an official test set. The three proofs of safety are counted apart: in bounds (every read and write by index stays inside its buffer), never to trap, and always to end. All three hold of 11% (7 of 62), which is the one figure the results page gives. Proved right: that it gives the right answer is proved. A function with no read by index, or nothing that can trap, is ticked only where a claim covers it, and a type or a constant has nothing to prove and is not. Computed from the committed list and results, never typed in.

**Not written yet:** `DeflateDecoder: read or written piece by piece`, `ZlibDecoder: read or written piece by piece`, `GzDecoder: the first member alone, the bytes after it left`, `GzDecoder and MultiGzDecoder: read or written piece by piece`, `GzDecoder and MultiGzDecoder::header`, `The decoders: new_with_buf`, `ZlibDecoder::new_with_decompress`, `The decoders: reset and reset_data`, `The decoders: try_finish and finish`, `The decoders: total_in and total_out`, `The decoders: get_ref, get_mut and into_inner`, `DeflateEncoder: a whole raw stream`, `DeflateEncoder: read or written piece by piece`, `ZlibEncoder: a whole zlib stream`, `ZlibEncoder: read or written piece by piece`, `GzEncoder: a whole gzip member`, `GzEncoder: read or written piece by piece`, `ZlibEncoder::new_with_compress`, `The encoders: reset`, `The encoders: try_finish and finish`, `The encoders: flush_finish`, `The encoders: total_in and total_out`, `The encoders: get_ref, get_mut and into_inner`, `Compression: new, none, fast, best and level`, `GzBuilder: a member's header, its name, comment, time, extra field and system`, `GzBuilder: write, read and buf_read`, `GzHeader: filename, extra, comment and operating_system`, `GzHeader: mtime, mtime_as_datetime and mtime_as_duration`, `Compress::new`, `Compress::new_with_window_bits`, `Compress::new_gzip`, `Compress::compress, compress_uninit and compress_vec, with FlushCompress`, `Compress::set_dictionary`, `Compress::set_level`, `Compress::reset`, `Compress::total_in and total_out`, `Decompress::new`, `Decompress::new_with_window_bits`, `Decompress::new_gzip`, `Decompress::decompress, decompress_uninit and decompress_vec, with FlushDecompress`, `Decompress::reset`, `Decompress::total_in and total_out`, `DecompressError and CompressError: Display`, `CompressError::message`, `Crc::amount`, `Crc::combine`, `CrcReader and CrcWriter`, `zlib.compressobj: strategy and memLevel`, `zlib.compressobj and decompressobj: copy`, `zlib.decompressobj: max_length and unconsumed_tail, to stop at a length and go on`, `zlib.decompressobj: unused_data and eof`, `gzip.GzipFile: seek, rewind and tell`, `gzip.open and GzipFile: a file by its name, as bytes or lines`.

**Partly written, and counted as not written:**

- `DecompressError::needs_dictionary`: says that a dictionary is needed, not which

**Left out on purpose:**

- `Debug text of every type`: text for Rust's own debugging
<!-- coverage:end deflate -->

## Feature coverage: lz4

<!-- coverage:begin lz4 -->
Counted by function, against the Rust crate lz4_flex 0.14.2, and Python's lz4 4.4.5 where it has more: 43 public functions, of which 42 are planned here.

| | of all functions | of the planned ones |
|---|---|---|
| Code | 27% (12 of 43) | 28% (12 of 42) |
| Tests | 27% (12 of 43) | 28% (12 of 42) |
| Proved in bounds | 16% (7 of 43) | 16% (7 of 42) |
| Proved never to trap | 16% (7 of 43) | 16% (7 of 42) |
| Proved to end | 16% (7 of 43) | 16% (7 of 42) |
| Proved right | 0% (0 of 43) | 0% (0 of 42) |

Code: we have it, for a program in Cinch; what Rust and Python can call is said elsewhere on this page. Tests: its answers were compared with the reference or an official test set. The three proofs of safety are counted apart: in bounds (every read and write by index stays inside its buffer), never to trap, and always to end. All three hold of 16% (7 of 43), which is the one figure the results page gives. Proved right: that it gives the right answer is proved. A function with no read by index, or nothing that can trap, is ticked only where a claim covers it, and a type or a constant has nothing to prove and is not. Computed from the committed list and results, never typed in.

**Not written yet:** `block::decompress_into, the caller's slice`, `block::decompress_size_prepended`, `block::decompress_into_with_dict`, `block::decompress_size_prepended_with_dict`, `block::uncompressed_size`, `block::compress_into, the caller's slice`, `block::compress_prepend_size`, `block::compress_with_dict`, `block::compress_into_with_dict`, `block::compress_prepend_size_with_dict`, `block::compress_into_with_table, and CompressTable`, `block::get_maximum_output_size`, `block::CompressError: its kinds and Display`, `frame::FrameDecoder: a legacy frame`, `frame::FrameDecoder: piece by piece`, `frame::FrameDecoder: get_ref, get_mut and into_inner`, `frame::FrameEncoder: piece by piece, and flush`, `frame::FrameEncoder: frame_info, get_ref, get_mut and into_inner`, `frame::FrameEncoder: finish and try_finish`, `frame::FrameEncoder::auto_finish, and AutoFinishEncoder`, `frame::FrameInfo::legacy_frame`, `Python: lz4.block.compress, high compression`, `Python: lz4.block.compress, acceleration`, `Python: lz4.frame.compress, compression levels`, `Python: lz4.frame.get_frame_info`, `Python: lz4.frame.LZ4FrameDecompressor: max_length, unused_data and eof`, `Python: lz4.frame.LZ4FrameFile: seek and tell`, `Python: lz4.frame.open and LZ4FrameFile: a file by its name, as bytes or lines`.

**Partly written, and counted as not written:**

- `frame::FrameInfo::block_size, and BlockSize`: not the 8 MiB blocks, which only a legacy frame has
- `frame::Error: its kinds and Display`: liblz4's error names, not the crate's kinds

**Left out on purpose:**

- `Debug text of every type`: text for Rust's own debugging
<!-- coverage:end lz4 -->

## Feature coverage: snappy

<!-- coverage:begin snappy -->
Counted by function, against the Rust crate snap 1.1.2, and python-snappy 0.5.3 where it has more: 25 public functions, of which 24 are planned here.

| | of all functions | of the planned ones |
|---|---|---|
| Code | 24% (6 of 25) | 25% (6 of 24) |
| Tests | 20% (5 of 25) | 20% (5 of 24) |
| Proved in bounds | 24% (6 of 25) | 25% (6 of 24) |
| Proved never to trap | 24% (6 of 25) | 25% (6 of 24) |
| Proved to end | 24% (6 of 25) | 25% (6 of 24) |
| Proved right | 0% (0 of 25) | 0% (0 of 24) |

Code: we have it, for a program in Cinch; what Rust and Python can call is said elsewhere on this page. Tests: its answers were compared with the reference or an official test set. The three proofs of safety are counted apart: in bounds (every read and write by index stays inside its buffer), never to trap, and always to end. All three hold of 24% (6 of 25), which is the one figure the results page gives. Proved right: that it gives the right answer is proved. A function with no read by index, or nothing that can trap, is ticked only where a claim covers it, and a type or a constant has nothing to prove and is not. Computed from the committed list and results, never typed in.

**Not written yet:** `raw::Decoder::decompress, into the caller's slice`, `read::FrameDecoder: piece by piece`, `read::FrameDecoder: get_ref, get_mut and into_inner`, `read::FrameEncoder: piece by piece`, `write::FrameEncoder: piece by piece, and flush`, `read::FrameEncoder and write::FrameEncoder: get_ref and get_mut`, `write::FrameEncoder::into_inner`, `IntoInnerError: error, into_error and into_inner`, `Error: equality`, `python-snappy: isValidCompressed`, `python-snappy: StreamDecompressor.check_format`, `python-snappy: StreamCompressor and StreamDecompressor, copy`, `python-snappy: stream_compress and stream_decompress, from file to file`, `python-snappy: hadoop_stream_compress`, `python-snappy: hadoop_stream_decompress`.

**Partly written, and counted as not written:**

- `raw::Encoder::compress, into the caller's slice`: says nothing when the slice is too small, and drops what does not fit
- `Error: its kinds`: fewer kinds, and without the lengths and offsets the crate's carry
- `Error: Display`: our own words, without the crate's numbers

**Left out on purpose:**

- `Debug text of every type`: text for Rust's own debugging
<!-- coverage:end snappy -->

## Feature coverage: zstd

<!-- coverage:begin zstd -->
Counted by function, against the Rust crate ruzstd 0.9.1, and Python 3.14's compression.zstd where it has more: 43 public functions, of which 41 are planned here.

| | of all functions | of the planned ones |
|---|---|---|
| Code | 6% (3 of 43) | 7% (3 of 41) |
| Tests | 6% (3 of 43) | 7% (3 of 41) |
| Proved in bounds | 6% (3 of 43) | 7% (3 of 41) |
| Proved never to trap | 6% (3 of 43) | 7% (3 of 41) |
| Proved to end | 6% (3 of 43) | 7% (3 of 41) |
| Proved right | 0% (0 of 43) | 0% (0 of 41) |

Code: we have it, for a program in Cinch; what Rust and Python can call is said elsewhere on this page. Tests: its answers were compared with the reference or an official test set. The three proofs of safety are counted apart: in bounds (every read and write by index stays inside its buffer), never to trap, and always to end. All three hold of 6% (3 of 43), which is the one figure the results page gives. Proved right: that it gives the right answer is proved. A function with no read by index, or nothing that can trap, is ticked only where a claim covers it, and a type or a constant has nothing to prove and is not. Computed from the committed list and results, never typed in.

**Not written yet:** `decoding::FrameDecoder::decode_all, into the caller's slice`, `decoding::FrameDecoder::decode_blocks, and BlockDecodingStrategy`, `decoding::FrameDecoder::decode_from_to`, `decoding::FrameDecoder: init and reset`, `decoding::FrameDecoder: collect, collect_to_writer, can_collect and Read`, `decoding::FrameDecoder::force_dict`, `decoding::FrameDecoder: set_max_window_size and max_window_size`, `decoding::FrameDecoder::content_size`, `decoding::FrameDecoder: get_checksum_from_data and get_calculated_checksum`, `decoding::FrameDecoder: bytes_read_from_source, blocks_decoded and is_finished`, `decoding::StreamingDecoder: one frame, piece by piece`, `decoding::StreamingDecoder: new_with_decoder and new_with_max_window_size`, `decoding::StreamingDecoder: get_ref, get_mut, into_inner, into_parts and into_frame_decoder`, `encoding::compress_to_vec`, `encoding::compress, from a reader to a writer`, `encoding::CompressionLevel: Uncompressed`, `encoding::CompressionLevel: Fastest`, `encoding::FrameCompressor: new, set_source, set_drain and compress`, `encoding::FrameCompressor: set_compression_level and compression_level`, `encoding::FrameCompressor: source, drain and their mut and take forms`, `encoding::FrameCompressor: new_with_matcher and replace_matcher, with Matcher`, `dictionary::create_raw_dict_from_source`, `dictionary::create_raw_dict_from_dir`, `Python: compress, levels past the crate's`, `Python: CompressionParameter and Strategy`, `Python: DecompressionParameter`, `Python: compress with a ZstdDict`, `Python: ZstdCompressor: compress and flush, piece by piece`, `Python: ZstdCompressor.set_pledged_input_size`, `Python: ZstdDecompressor: max_length, unused_data and eof`, `Python: ZstdDict: dict_id, dict_content and as_prefix`, `Python: train_dict`, `Python: finalize_dict`, `Python: get_frame_info`, `Python: get_frame_size`, `Python: ZstdFile: seek and tell`, `Python: open and ZstdFile: a file by its name, as bytes or lines`.

**Partly written, and counted as not written:**

- `decoding::errors: the kinds and Display`: libzstd's kinds and texts, not the crate's

**Left out on purpose:**

- `ruzstd::io`: Rust's own std::io, or what stands in for it where there is none
- `Debug text of every type`: text for Rust's own debugging
<!-- coverage:end zstd -->

## Feature coverage: bzip2

<!-- coverage:begin bzip2 -->
Counted by function, against the Rust crate bzip2 0.6.1, and Python 3.14's bz2 where it has more: 25 public functions, of which 24 are planned here.

| | of all functions | of the planned ones |
|---|---|---|
| Code | 8% (2 of 25) | 8% (2 of 24) |
| Tests | 8% (2 of 25) | 8% (2 of 24) |
| Proved in bounds | 8% (2 of 25) | 8% (2 of 24) |
| Proved never to trap | 8% (2 of 25) | 8% (2 of 24) |
| Proved to end | 8% (2 of 25) | 8% (2 of 24) |
| Proved right | 0% (0 of 25) | 0% (0 of 24) |

Code: we have it, for a program in Cinch; what Rust and Python can call is said elsewhere on this page. Tests: its answers were compared with the reference or an official test set. The three proofs of safety are counted apart: in bounds (every read and write by index stays inside its buffer), never to trap, and always to end. All three hold of 8% (2 of 25), which is the one figure the results page gives. Proved right: that it gives the right answer is proved. A function with no read by index, or nothing that can trap, is ticked only where a claim covers it, and a type or a constant has nothing to prove and is not. Computed from the committed list and results, never typed in.

**Not written yet:** `MultiBzDecoder: piece by piece`, `BzDecoder: the first stream alone, the bytes after it left`, `BzDecoder: read or written piece by piece`, `The decoders: try_finish and finish`, `The decoders: total_in and total_out`, `The decoders: get_ref, get_mut and into_inner`, `BzEncoder: a whole stream`, `BzEncoder: read or written piece by piece`, `BzEncoder: try_finish and finish`, `BzEncoder: total_in and total_out`, `BzEncoder: get_ref, get_mut and into_inner`, `Compression: new, try_new, none, fast, best and level`, `Compress::new, its level and work factor`, `Compress::compress, compress_uninit and compress_vec, with Action`, `Compress::total_in and total_out`, `Decompress::new, and its small form`, `Decompress::decompress, decompress_uninit and decompress_vec`, `Decompress::total_in and total_out`, `Python: BZ2Decompressor: max_length, unused_data and eof`, `Python: BZ2File: seek and tell`, `Python: open and BZ2File: a file by its name, as bytes or lines`.

**Partly written, and counted as not written:**

- `Error: Display`: our own words, not the crate's

**Left out on purpose:**

- `Debug text of every type`: text for Rust's own debugging
<!-- coverage:end bzip2 -->

## Feature coverage: brotli

<!-- coverage:begin brotli -->
Counted by function, against the Rust crate brotli 8.0.4 with its brotli-decompressor 5.0.3, less the modules it makes public only as parts of its encoder and its C interface, and google/brotli's Python module 1.2.1 where it has more: 60 public functions, of which 52 are planned here.

| | of all functions | of the planned ones |
|---|---|---|
| Code | 6% (4 of 60) | 7% (4 of 52) |
| Tests | 6% (4 of 60) | 7% (4 of 52) |
| Proved in bounds | 5% (3 of 60) | 5% (3 of 52) |
| Proved never to trap | 5% (3 of 60) | 5% (3 of 52) |
| Proved to end | 5% (3 of 60) | 5% (3 of 52) |
| Proved right | 0% (0 of 60) | 0% (0 of 52) |

Code: we have it, for a program in Cinch; what Rust and Python can call is said elsewhere on this page. Tests: its answers were compared with the reference or an official test set. The three proofs of safety are counted apart: in bounds (every read and write by index stays inside its buffer), never to trap, and always to end. All three hold of 5% (3 of 60), which is the one figure the results page gives. Proved right: that it gives the right answer is proved. A function with no read by index, or nothing that can trap, is ticked only where a claim covers it, and a type or a constant has nothing to prove and is not. Computed from the committed list and results, never typed in.

**Not written yet:** `BrotliDecompressCustomDict, BrotliDecompressCustomIoCustomDict`, `BrotliState: new`, `BrotliState: new_with_custom_dictionary`, `BrotliDecompressStream; python-brotli: Decompressor.process`, `BrotliDecoderHasMoreOutput; python-brotli: Decompressor.can_accept_more_data`, `BrotliDecoderIsFinished; python-brotli: Decompressor.is_finished`, `BrotliDecoderTakeOutput`, `Decompressor: new and read`, `Decompressor: with a custom dictionary`, `DecompressorWriter: new and write`, `DecompressorWriter: with a custom dictionary`, `DecompressorWriter: close`, `Decompressor, DecompressorWriter: get_ref, get_mut, into_inner`, `BrotliCompress; python-brotli: compress`, `BrotliCompressCustomIoCustomDict`, `BrotliEncoderStateStruct: new; python-brotli: Compressor`, `BrotliEncoderStateStruct: compress_stream; python-brotli: Compressor.process, flush, finish`, `BrotliEncoderStateStruct: set_custom_dictionary`, `BrotliEncoderStateStruct: is_finished`, `BrotliEncoderStateStruct: has_more_output`, `BrotliEncoderStateStruct: take_output`, `BrotliEncoderStateStruct: input_block_size, copy_input_to_ring_buffer, write_data`, `BrotliEncoderInitParams`, `BrotliEncoderParams: mode`, `BrotliEncoderParams: quality`, `BrotliEncoderParams: lgwin`, `BrotliEncoderParams: lgblock`, `BrotliEncoderParams: size_hint`, `BrotliEncoderParams: large_window`, `BrotliEncoderParams: use_dictionary`, `BrotliEncoderParams: catable, appendable, bare_stream, byte_align`, `BrotliEncoderParams: magic_number`, `BrotliEncoderParams: disable_literal_context_modeling, avoid_distance_prefix_search`, `BrotliEncoderParams: favor_cpu_efficiency`, `BrotliEncoderParams: the settings of log_meta_block and its detectors`, `BrotliEncoderMaxCompressedSize`, `BrotliEncoderMaxCompressedSizeMulti`, `CompressorReader: new, with_params and read`, `CompressorWriter: new, with_params and write`, `CompressorReader, CompressorWriter: get_ref, get_mut, into_inner`, `compress_multi, compress_multi_no_threadpool`, `new_work_pool, compress_worker_pool`, `BroCatli: new, new_with_window_size, try_new_with_window_size`, `BroCatli: new_brotli_file and stream`, `BroCatli: finish`, `BroCatli: serialize_to_buffer, deserialize_from_buffer`, `VERSION, BrotliEncoderVersion; python-brotli: version`.

**Partly written, and counted as not written:**

- `BrotliDecompress`: takes the whole stream and gives the whole output, where the crate copies from a reader to a writer

**Left out on purpose:**

- `BrotliDecompressCustomAlloc`, `DecompressorCustomAlloc, DecompressorWriterCustomAlloc`, `BrotliCompressCustomAlloc`, `CompressorReaderCustomAlloc, CompressorWriterCustomAlloc`: hands Rust the caller's own memory; Cinch's runtime manages memory
- `BrotliDecompressCustomIo`, `DecompressorCustomIo, DecompressorWriterCustomIo`, `BrotliCompressCustomIo`, `CompressorReaderCustomIo, CompressorWriterCustomIo`: Rust's I/O traits for programs without its standard library
<!-- coverage:end brotli -->
