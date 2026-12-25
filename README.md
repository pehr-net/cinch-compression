# cinch-compression

Compression codecs for Cinch, written in Cinch and judged against the Rust crates and Python
packages a program would otherwise call: DEFLATE (with the zlib and gzip framings) first, then
LZ4, Snappy, Zstandard, bzip2 and Brotli, a directory each. Every one timed so far is slower than
its Rust crate (Speed, below); Brotli has not been timed. **Status: in development; nothing here
is a release.** The table says how far each codec is.

## What works

| Codec | Decompress | Compress | Directory |
| --- | --- | --- | --- |
| DEFLATE, zlib, gzip | passes conformance (21,282 cases) | not started | deflate/ |
| Zstandard | passes conformance (31,380 cases) | the standard library's | zstd/ |
| LZ4, block and frame, both ways | passes conformance (33,060 cases) | passes, the same run | lz4/ |
| Snappy, block and framed | passes conformance (23,074 cases) | passes, the same run | snappy/ |
| bzip2 | passes conformance (10,299 cases) | not started | bzip2/ |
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
twelve sections (lz4/conformance.py says each in full): vectors and golden files; blocks and frames
at fast and HC levels; prefixes; changed bytes; joined and skippable frames; dictionaries; the
output cap and content sizes that lie; whole Silesia files. A frame's refusal must carry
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
process, on three whole Silesia files (dickens, xml and x-ray), on chatg on 2026-12-25 with
nothing else running: ten launches, Cinch as upstream ships it (dd48b4847, `--opt 2`), the port at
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
| Zstandard, a level 3 frame | decompress | ruzstd: 2.4 to 3.7 | compression.zstd: 8.2 to 11.5 |
| bzip2 | decompress | bzip2: 3.2 to 4.6 | bz2: 2.6 to 3.7 |

libzstd in C, through the zstd crate, is 11.3 to 15.5 times as fast as our Zstandard. gzip framing
costs us more than zlib framing on the same data (193 ms against 118 on dickens), and flate2
and Python nothing. The framings differ in their checksum, CRC-32 against Adler-32.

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
supplies theirs, and names the machines below:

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
python3 ../cinch-ports/run.py compare --target girdwood    # timing: chatg, in a window; the five codecs beside their Rust crates and Python packages, about 25 minutes
python3 ../cinch-ports/run.py triage --target girdwood     # timing: chatg, in a window
```

`port.json` names the steps; each is a script in `steps/`. cinch-bindings' `project/route`
ships with the tree as a source, so the `crates` and `pypi` routes build. Timing steps run only
on chatg inside a window the hub opens; everything else runs on either VM.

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
