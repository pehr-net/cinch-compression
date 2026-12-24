# scratch

A run's leavings: test output saved by hand, one-off comparisons, notes from a session.
Everything here but this file is ignored by git and never shipped to the VM
(`infra/conf.py` SHIPPED is an allowlist). Text may stay; anything else is removed when the
activity that wrote it is done.

## deflate-proofs (2026-12-23)

`proofs/`: probe-redundant-diverges.patch, every `#[diverges]` removed (members' too).
Callgrind baseline, b533a88, chatg, probe at --opt 2, whole process, Ir:
dickens 1,448,576,720; x-ray 2,309,244,041; xml 330,436,403.

## Queued: zlib-rs and ruzstd join the triage (cinch-bindings 5819403)
- ruzstd: `foreign import ccall "=ruzstd::encoding::CompressionLevel::Fastest" fastest: [IO] Held`,
  passed as `Given` (`g <- give lvl`) to `ruzstd::encoding::compress_to_vec(&[u8], _)`.
- zlib-rs: plain functions in competitors/ (inflate_into over decompress_slice with
  InflateConfig { window_bits }, its deflate twin over compress_slice, compress_bound for the
  size), declared `Buffer -> Held -> [IO] I64`; `out <- zeroes n`, call, `buffer-bytes out`.
- The record says these timings include the wrapper functions, in each implementation's `via`
  and in the notes. Forms: cinch-bindings docs/route-types.md.
