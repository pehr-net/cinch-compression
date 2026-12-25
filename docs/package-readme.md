# cinch-compression

DEFLATE, zlib, gzip, bzip2 and LZ4 decompression, and LZ4 compression, from a library written in
[Cinch](https://github.com/iand675/cinch) and called from Python or Rust as an ordinary
package. The package carries the compiled library, so calling it needs no Cinch compiler and
no zlib, liblz4 or libbz2.

Each decompressor takes the compressed bytes and the most bytes to give back, negative for no
limit. Set a limit for input you do not trust: a small DEFLATE stream can expand about a
thousandfold, and one bzip2 block of a few dozen bytes can stand for 45 MB.

| function | input |
| --- | --- |
| `inflate` | a raw DEFLATE stream (RFC 1951) |
| `zlib_decompress` | a zlib stream (RFC 1950) |
| `gzip_decompress` | a gzip file of one or more members (RFC 1952) |
| `bzip2_decompress` | a bzip2 file of one or more streams; bytes after the last are ignored, as bzip2 does |
| `lz4_frame_decompress` | one or more LZ4 frames, skippable ones included |
| `lz4_block_decompress` | one raw LZ4 block |
| `lz4_frame_compress` | any bytes, made one LZ4 frame |
| `lz4_block_compress` | any bytes, made one raw LZ4 block |

The two compressors take the bytes alone, and refuse nothing. A raw LZ4 block carries neither its
size nor a checksum: keep the size beside it, give it as the limit and compare the length that
comes back. A frame can carry both, and `lz4_frame_decompress` checks what a frame carries;
`lz4_frame_compress` writes neither a content size nor a content checksum.

## Python

```python
import cinch_compression

data = cinch_compression.gzip_decompress(packed, 1 << 20)   # bytes, at most 1 MiB
small = cinch_compression.lz4_frame_compress(data)
```

Input a function refuses raises
`cinch_compression.CinchError`, whose `code` says why.

## Rust

```rust
let data: Vec<u8> = cinch_compression::gzip_decompress(&packed, 1 << 20)?;
```

The same functions, each giving `Result<Vec<u8>, Error>` with the same `code`.

## Codes

| code | why the input was refused |
| --- | --- |
| 1 | it is corrupt |
| 2 | it ends early |
| 3 | its output passes the limit |
| 4 | it is a zlib stream that needs a preset dictionary |

## Limits

One call takes the whole input and gives the whole output: there is no streaming. Only LZ4
compresses, at one level, and LZ4 dictionaries are not offered. The limit is on the bytes given
back; a decoder's working memory comes on top of it. The built library is for Linux on x86-64.
