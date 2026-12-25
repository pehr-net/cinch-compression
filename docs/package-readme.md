# cinch-compression

DEFLATE, zlib, gzip, Snappy and Zstandard decompression, and Snappy compression, from a library
written in [Cinch](https://github.com/iand675/cinch) and called from Python or Rust as an
ordinary package. The package carries the compiled library, so calling it needs no Cinch
compiler and none of zlib, libsnappy or libzstd.

Each decompressor takes the compressed bytes and the most bytes to give back, negative for no
limit. Set a limit for input you do not trust: a few bytes of DEFLATE can expand about a
thousandfold, and of Zstandard far more.

## Python

```python
import cinch_compression

data = cinch_compression.gzip_decompress(packed, 1 << 20)   # bytes, at most 1 MiB
```

| function | what it takes |
| --- | --- |
| `inflate(input, max_out)` | a raw DEFLATE stream (RFC 1951) |
| `zlib_decompress(input, max_out)` | a zlib stream (RFC 1950) |
| `gzip_decompress(input, max_out)` | a gzip file of one or more members (RFC 1952) |
| `snappy_decompress(input, max_out)` | a Snappy block |
| `snappy_frame_decompress(input, max_out)` | a stream in Snappy's framing format |
| `snappy_compress(input)` | bytes to compress as a Snappy block |
| `snappy_frame_compress(input)` | bytes to compress in Snappy's framing format |
| `zstd_decompress(input, max_out)` | one or more Zstandard frames (RFC 8878) |
| `zstd_decompress_with_dictionary(input, dictionary, max_out)` | the same, with the dictionary they were made with |

Input a function refuses raises `cinch_compression.CinchError`, whose `code` says why.

## Rust

```rust
let data: Vec<u8> = cinch_compression::gzip_decompress(&packed, 1 << 20)?;
```

The same functions, each giving `Result<Vec<u8>, Error>` with the same `code`.

## Codes

| code | why the input was refused |
| --- | --- |
| 1 | it is corrupt |
| 2 | it ends early, or, for Zstandard, goes on after its last frame |
| 3 | its output passes the limit |
| 4 | it needs a dictionary: a zlib stream's, which cannot be given, or a Zstandard one other than the one given |
| 5 | it is too long to compress as one Snappy block, which holds under 4 GiB |
| 6 | it is a Zstandard frame with a reserved bit set, or a window of 4 GiB or more |

## Limits

One call takes the whole input and gives the whole output: there is no streaming. Only Snappy
compresses. A result over four times the input's size, and 256 bytes, is decompressed twice:
the first call finds the size. The built library is for Linux on x86-64.
