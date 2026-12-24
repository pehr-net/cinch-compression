# scratch

A run's leavings: test output saved by hand, one-off comparisons, notes from a session.
Everything here but this file is ignored by git and never shipped to the VM
(`infra/conf.py` SHIPPED is an allowlist). Text may stay; anything else is removed when the
activity that wrote it is done.

## deflate-proofs (2026-12-23)

`proofs/`: probe-redundant-diverges.patch, every `#[diverges]` removed (members' too).
Callgrind baseline, b533a88, chatg, probe at --opt 2, whole process, Ir:
dickens 1,448,576,720; x-ray 2,309,244,041; xml 330,436,403.
