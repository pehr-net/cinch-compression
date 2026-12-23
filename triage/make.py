#!/usr/bin/env python3
"""Compress each named corpus file once per codec with its reference library, the input every
decompressor in the triage reads.

    make.py CORPUS_DIR OUT_DIR NAME...

Writes OUT_DIR/NAME (a link to the corpus file) and beside it NAME.deflate, .zlib, .gz (zlib
1.3 through Python's zlib and gzip, level 6), .lz4 (liblz4's block format, its default mode,
no size prefix), .snappy (libsnappy's raw format), .zst (libzstd, level 3) and .bz2 (libbzip2,
level 9): the C libraries the Rust crates and Python packages are measured against, at their
default levels. Prints `NAME OUT_DIR/NAME` per file, one line, for triage.cinch's command line.

OUT_DIR is a cache (CACHEDIR.TAG and a .gitignore of `*`), rebuilt from the corpus; a file
already there is kept, so a rerun writes nothing.
"""

import bz2
import gzip
import sys
import zlib
from compression import zstd
from pathlib import Path

import lz4.block
import snappy

CODECS = {
    ".deflate": lambda b: zlib.compress(b, 6, -15),
    ".zlib": lambda b: zlib.compress(b, 6),
    ".gz": lambda b: gzip.compress(b, 6, mtime=0),
    ".lz4": lambda b: lz4.block.compress(b, store_size=False),
    ".snappy": snappy.compress,
    ".zst": lambda b: zstd.compress(b, 3),
    ".bz2": lambda b: bz2.compress(b, 9),
}


def main():
    corpus, out, names = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    (out / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n"
                                      "# The triage's compressed corpus (cinch-compression triage/make.py).\n")
    (out / ".gitignore").write_text("*\n")
    pairs = []
    for name in names:
        raw = out / name
        if not raw.exists():
            raw.symlink_to(corpus / name)
        data = None
        for suffix, compress in CODECS.items():
            dest = out / (name + suffix)
            if not dest.exists():
                data = data if data is not None else raw.read_bytes()
                tmp = dest.with_suffix(dest.suffix + ".tmp")
                tmp.write_bytes(compress(data))
                tmp.rename(dest)
        pairs += [name, str(raw)]
    print(" ".join(pairs))


if __name__ == "__main__":
    main()
