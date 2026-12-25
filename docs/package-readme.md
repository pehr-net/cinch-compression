# cinch-compression

DEFLATE, zlib and gzip decompression from a library written in
[Cinch](https://github.com/iand675/cinch) and called from Python or Rust as an ordinary
package. The package carries the compiled library, so calling it needs no Cinch compiler and
no zlib.

Each function takes the compressed bytes and the most bytes to give back, negative for no limit.
Set a limit for input you do not trust: a small stream can expand about a thousandfold.

## Python

```python
import cinch_compression

data = cinch_compression.gzip_decompress(packed, 1 << 20)   # bytes, at most 1 MiB
```

`inflate` reads a raw DEFLATE stream (RFC 1951), `zlib_decompress` a zlib stream (RFC 1950) and
`gzip_decompress` a gzip file of one or more members (RFC 1952). Input it refuses raises
`cinch_compression.CinchError`, whose `code` says why.

## Rust

```rust
let data: Vec<u8> = cinch_compression::gzip_decompress(&packed, 1 << 20)?;
```

The same three functions, each giving `Result<Vec<u8>, Error>` with the same `code`.

## Codes

| code | why the input was refused |
| --- | --- |
| 1 | it is corrupt |
| 2 | it ends early |
| 3 | its output passes the limit |
| 4 | it is a zlib stream that needs a preset dictionary |

## Limits

One call takes the whole input and gives the whole output: there is no streaming, and nothing
compresses. The built library is for Linux on x86-64.
