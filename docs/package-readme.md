# cinch-compression

DEFLATE, zlib, gzip, Snappy, Zstandard, LZ4, bzip2 and Brotli decompression, and Snappy and LZ4
compression, from a library written in [Cinch](https://github.com/iand675/cinch) and called from Python or Rust as an
ordinary package. The package carries the compiled library, so calling it needs no Cinch
compiler and none of zlib, libsnappy, libzstd, liblz4, libbz2 or libbrotli.

Each decompressor takes the compressed bytes and the most bytes to give back, negative for no
limit. Set a limit for input you do not trust: a few bytes of DEFLATE can expand about a
thousandfold, of Zstandard far more, and 46 bytes of bzip2 can stand for 45 MB.

## Warning: hostile input

**Until this is repaired, don't decompress data from people you don't trust with the DEFLATE, zlib, gzip,
Zstandard or Brotli functions.** The limit on the output holds, but a small file can still do harm in spite of
it. We found this by reading the code. None of it has been run, and the figures are calculated.

- **When memory runs out, your whole program ends**, Python included, with no exception to catch. That
  happens past 8 GiB of live memory, or when the system refuses more. One Zstandard frame of about 2 GiB that
  doesn't state its size can cause it, whatever the limit.
- **Many tiny Zstandard frames or gzip members keep a decoder busy**, for a time that grows with the square of the
  input's size. So do empty DEFLATE blocks, Brotli context maps, and small Zstandard frames read with a dictionary, at
  thousands of steps for each input byte.

For Snappy, LZ4 and bzip2 we found nothing like this when a limit is given. Always give one.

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
| `lz4_frame_decompress(input, max_out)` | one or more LZ4 frames, skippable ones included |
| `lz4_block_decompress(input, max_out)` | a raw LZ4 block |
| `lz4_frame_compress(input)` | bytes to compress as one LZ4 frame |
| `lz4_block_compress(input)` | bytes to compress as a raw LZ4 block |
| `bzip2_decompress(input, max_out)` | a bzip2 file of one or more streams; bytes after the last are ignored, as bzip2 does |
| `brotli_decompress(input, max_out)` | a Brotli stream (RFC 7932); bytes after it are refused |

A raw LZ4 block carries neither its size nor a checksum: keep the size beside it, give it as the
limit and compare the length that comes back. `lz4_frame_decompress` checks the size and the
checksums a frame carries; `lz4_frame_compress` writes only the header's own.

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
and LZ4 compress, each at one level, and LZ4 dictionaries are not offered. The limit is on the
bytes given back; a decoder's working memory comes on top of it. A result over four times the
input's size, and 256 bytes, is decompressed twice: the first call finds the size. The built library is for Linux on x86-64.
