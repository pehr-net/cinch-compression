//! lz4_flex's verdict on each input, for lz4/conformance.py:
//!
//!     lz4-judge MODE [DICT]
//!
//! MODE is `plain` (frames), `block`, `block-dict` with a dictionary file, or `compress` or
//! `compress-frame`, whose line is of the compressed bytes; a block's record
//! is its output size in eight bytes and then the block, as lz4/cli.cinch reads it. Standard
//! input is records, each an eight-byte length and that many bytes; every number is least
//! significant first. One line per record on standard output: `ok LENGTH CRC32`,
//! `refused MESSAGE` for a block's fault, or `frame ERROR` for a frame's own.

use lz4_flex::block::{compress, decompress, decompress_with_dict};
use lz4_flex::frame::{Error, FrameDecoder, FrameEncoder};
use std::io::{self, Read, Write};

fn good(out: &[u8]) -> String {
    format!("ok {} {}", out.len(), crc32fast::hash(out))
}

/// The name liblz4 gives the same fault.
fn name(e: &Error) -> &'static str {
    match e {
        Error::UnsupportedBlocksize(_) | Error::BlockTooBig => "ERROR_maxBlockSize_invalid",
        Error::UnsupportedVersion(_) => "ERROR_headerVersion_wrong",
        Error::WrongMagicNumber => "ERROR_frameType_unknown",
        Error::ReservedBitsSet => "ERROR_reservedFlag_set",
        Error::HeaderChecksumError => "ERROR_headerChecksum_invalid",
        Error::BlockChecksumError => "ERROR_blockChecksum_invalid",
        Error::ContentChecksumError => "ERROR_contentChecksum_invalid",
        Error::ContentLengthError { .. } => "ERROR_frameSize_wrong",
        _ => "other",
    }
}

fn frames(data: &[u8]) -> String {
    let mut out = Vec::new();
    match FrameDecoder::new(data).read_to_end(&mut out) {
        Ok(_) => good(&out),
        Err(e) => match e.get_ref().and_then(|e| e.downcast_ref::<Error>()) {
            Some(Error::DecompressionError(e)) => format!("refused {e}"),
            Some(e) => format!("frame {}", name(e)),
            None if e.kind() == io::ErrorKind::UnexpectedEof => "truncated".into(),
            None => format!("frame other: {e}"),
        },
    }
}

fn block(data: &[u8], dict: Option<&[u8]>) -> String {
    let (size, block) = data.split_at(8);
    let size = u64::from_le_bytes(size.try_into().unwrap()) as usize;
    let got = match dict {
        Some(d) => decompress_with_dict(block, size, d),
        None => decompress(block, size),
    };
    match got {
        Ok(out) => good(&out),
        Err(e) => format!("refused {e}"),
    }
}

/// `lz4-judge MODE TIMES FILE`: lz4_flex's side of lz4/count.cinch.
fn count(mode: &str, times: usize, path: &str) -> io::Result<()> {
    let data = std::fs::read(path)?;
    let mut last = 0;
    for _ in 0..times {
        last = if mode == "compress" {
            compress(&data).len()
        } else {
            let (size, block) = data.split_at(8);
            let size = u64::from_le_bytes(size.try_into().unwrap()) as usize;
            decompress(block, size).map_err(io::Error::other)?.len()
        };
    }
    println!("{last}");
    Ok(())
}

fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let [mode, times, path] = &args[..] {
        return count(mode, times.parse().unwrap_or(0), path);
    }
    let dict = args.get(1).map(std::fs::read).transpose()?;
    let mut input = io::stdin().lock();
    let mut said = io::stdout().lock();
    let mut len = [0; 8];
    while input.read_exact(&mut len).is_ok() {
        let mut data = vec![0; u64::from_le_bytes(len) as usize];
        input.read_exact(&mut data)?;
        let line = match args[0].as_str() {
            "plain" => frames(&data),
            "compress" => good(&compress(&data)),
            "compress-frame" => {
                let mut w = FrameEncoder::new(Vec::new());
                w.write_all(&data)?;
                good(&w.finish().map_err(io::Error::other)?)
            }
            _ => block(&data, dict.as_deref()),
        };
        writeln!(said, "{line}")?;
    }
    Ok(())
}
