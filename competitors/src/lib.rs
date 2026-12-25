//! The plain Rust a program writes around zlib-rs's one-shot `decompress_slice` and
//! `compress_slice`, which take a config struct with public fields and no constructor taking
//! them, and return a tuple whose slice borrows the output (cinch-bindings docs/gaps.md, g9).
//! Each builds the config, writes into the `&mut [u8]` the route lends (a `Buffer`), and
//! returns the length written, or -1 when zlib-rs does not answer `Ok`. Everything else
//! triage/triage.cinch calls in the crates by path, through cinch-bindings' crates route.

// The clocks compare.cinch reads around each call.
pub mod clocks;

use zlib_rs::{DeflateConfig, InflateConfig, ReturnCode, compress_bound, compress_slice, decompress_slice};

/// Inflates `input` into `output`: zlib framing at `window_bits` 8 to 15, raw DEFLATE at -8 to
/// -15, gzip at 24 to 31. The bytes written, or -1.
pub fn inflate_into(output: &mut [u8], input: &[u8], window_bits: i32) -> i64 {
    match decompress_slice(output, input, InflateConfig { window_bits }) {
        (out, ReturnCode::Ok) => out.len() as i64,
        _ => -1,
    }
}

/// Deflates `input` into `output` at `level` 0 to 9, framed as `window_bits` says (as
/// `inflate_into`). The bytes written, or -1.
pub fn deflate_into(output: &mut [u8], input: &[u8], level: i32, window_bits: i32) -> i64 {
    let config = DeflateConfig { window_bits, ..DeflateConfig::new(level) };
    match compress_slice(output, input, config) {
        (out, ReturnCode::Ok) => out.len() as i64,
        _ => -1,
    }
}

/// The most bytes `deflate_into` can write for `len` bytes in.
pub fn deflate_bound(len: usize) -> usize {
    compress_bound(len)
}
