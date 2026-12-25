"""Write brotli/tables.cinch, the decoder's constant data, from google/brotli's dictionary and the
RFC's lists: `python3 -I brotli/tables.py DICTIONARY_BIN > brotli/tables.cinch`, DICTIONARY_BIN
being c/common/dictionary.bin at the pin (upstream.json). Data only: string constants, which
Cinch keeps once in the program and reads in place.

Every table is checked here by the CRC-32 RFC 7932 gives for it (7.1, appendices A and B), and
again as the built decoder holds it (brotli/conformance.py, `tables`).
"""

import sys
import unicodedata
import zlib
from pathlib import Path

NDBITS = [0, 0, 0, 0, 10, 10, 11, 11, 10, 10, 10, 10, 10, 9, 9, 8, 7, 7, 8, 7, 7, 6, 6, 5, 5]
STAND_IN = 0x7F  # the byte that marks one the string cannot hold; the dictionary has none
PAD = 8          # past the last word, so that eight bytes can be read from any place in a word

# RFC 7932 appendix B, one a line: prefix, transform, suffix. I identity; F, A ferment first, all;
# a to i omit the first 1 to 9; r to z omit the last 1 to 9.
TRANSFORMS = r'''
||I||
||I| |
| |I| |
||a||
||F| |
||I| the |
| |I||
|s |I| |
||I| of |
||F||
||I| and |
||b||
||r||
|, |I| |
||I|, |
| |F| |
||I| in |
||I| to |
|e |I| |
||I|"|
||I|.|
||I|">|
||I|\n|
||t||
||I|]|
||I| for |
||c||
||s||
||I| a |
||I| that |
| |F||
||I|. |
|.|I||
| |I|, |
||d||
||I| with |
||I|'|
||I| from |
||I| by |
||e||
||f||
| the |I||
||u||
||I|. The |
||A||
||I| on |
||I| as |
||I| is |
||x||
||r|ing |
||I|\n\t|
||I|:|
| |I|. |
||I|ed |
||i||
||g||
||w||
||I|(|
||F|, |
||y||
||I| at |
||I|ly |
| the |I| of |
||v||
||z||
| |F|, |
||F|"|
|.|I|(|
||A| |
||F|">|
||I|="|
| |I|.|
|.com/|I||
| the |I| of the |
||F|'|
||I|. This |
||I|,|
|.|I| |
||F|(|
||F|.|
||I| not |
| |I|="|
||I|er |
| |A| |
||I|al |
| |A||
||I|='|
||A|"|
||F|. |
| |I|(|
||I|ful |
| |F|. |
||I|ive |
||I|less |
||A|'|
||I|est |
| |F|.|
||A|">|
| |I|='|
||F|,|
||I|ize |
||A|.|
|\xa0|I||
| |I|,|
||F|="|
||A|="|
||I|ous |
||A|, |
||F|='|
| |F|,|
| |A|="|
| |A|, |
||A|,|
||A|(|
||A|. |
| |A|.|
||A|='|
| |A|. |
| |F|="|
| |A|='|
| |F|='|
'''
KINDS = 'IFAabcdefghirstuvwxyz'  # in the order of appendix B's numbers, 0 to 20


def lut0():
    """Lut0 of 7.1, by its rows."""
    rows = [
        [0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 4, 0, 0, 4, 0, 0], [0] * 16,
        [8, 12, 16, 12, 12, 20, 12, 16, 24, 28, 12, 12, 32, 12, 36, 12],
        [44, 44, 44, 44, 44, 44, 44, 44, 44, 44, 32, 32, 24, 40, 28, 12],
        [12, 48, 52, 52, 52, 48, 52, 52, 52, 48, 52, 52, 52, 52, 52, 48],
        [52, 52, 52, 52, 52, 48, 52, 52, 52, 52, 52, 24, 12, 28, 12, 12],
        [12, 56, 60, 60, 60, 56, 60, 60, 60, 56, 60, 60, 60, 60, 60, 56],
        [60, 60, 60, 60, 60, 56, 60, 60, 60, 60, 60, 24, 12, 28, 12, 0]]
    return [v for r in rows for v in r] + [0, 1] * 32 + [2, 3] * 32


def lut1():
    """Lut1 of 7.1: 0 control, 1 punctuation, 2 digit or capital, 3 small letter, by byte."""
    def kind(b):
        if b < 128:
            c = chr(b)
            return 3 if 'a' <= c <= 'z' else 2 if c.isdigit() or 'A' <= c <= 'Z' else 1 if ' ' < c <= '~' else 0
        return 2 if b >= 224 else 0
    return [kind(b) for b in range(256)]


def lut2():
    """Lut2 of 7.1: how far a byte is from 0, as a signed number, in 8 steps."""
    return [0] + [1] * 15 + [2] * 48 + [3] * 64 + [4] * 64 + [5] * 48 + [6] * 15 + [7]


def contexts():
    """For each context mode, what the last byte gives and what the one before it gives; the
    context is the two together (7.1)."""
    zero, u, v, s = [0] * 256, lut0(), lut1(), lut2()
    return bytes([b & 63 for b in range(256)] + zero + [b >> 2 for b in range(256)] + zero
                 + u + v + [x << 3 for x in s] + s)


def check(name, data, length, crc):
    if len(data) != length or zlib.crc32(data) != crc:
        sys.exit(f'{name}: {len(data)} bytes, CRC-32 {zlib.crc32(data):#010x}; the RFC has {length}, {crc:#010x}')


def transforms():
    """The 121 transforms, 16 bytes each: prefix length, prefix in 5, kind, suffix length, suffix
    in 8."""
    out, plain = [], b''
    for line in TRANSFORMS.strip('\n').split('\n'):
        _, prefix, kind, suffix, _ = line.replace(r'\n', '\n').replace(r'\t', '\t').replace(r'\xa0', '\xa0').split('|')
        p, s = prefix.encode(), suffix.encode()
        plain += p + b'\0' + bytes([KINDS.index(kind)]) + s + b'\0'
        out.append(str(len(p)).encode() + p.ljust(5, b'_') + kind.encode() + str(len(s)).encode() + s.ljust(8, b'_'))
    check('transforms', plain, 648, 0x3d965f81)
    return b''.join(out)


def literal(data):
    """`data`, which is UTF-8, as a Cinch string literal: what does not print is escaped."""
    plain = {'\\': '\\\\', '"': '\\"'}
    return '"' + ''.join(plain.get(c) or (c if c == ' ' or unicodedata.category(c)[0] in 'LMNPS' else f'\\u{{{ord(c):x}}}')
                         for c in data.decode()) + '"'


def valid(data):
    """`data` with each byte that is not UTF-8 replaced, and those bytes with their places."""
    out, lost = bytearray(data), []
    while True:
        try:
            out.decode()
        except UnicodeDecodeError as e:
            lost += [(i, out[i]) for i in range(e.start, e.end)]
            out[e.start:e.end] = bytes([STAND_IN]) * (e.end - e.start)
        else:
            return bytes(out), lost


def main():
    words = Path(sys.argv[1]).read_bytes()
    check('dictionary', words, 122784, 0x5136cb04)
    check('Lut0', bytes(lut0()), 256, 0x8e91efb7)
    check('Lut1', bytes(lut1()), 256, 0xd01a32f4)
    check('Lut2', bytes(lut2()), 256, 0x0dd7a0d6)
    if STAND_IN in words:
        sys.exit('the dictionary holds the stand-in byte')
    print('''-- DO NOT CHANGE - Autogenerated by brotli/tables.py. Edit it, or the pin in upstream.json, instead.
-- Upstream (upstream.json): google/brotli v1.2.1 at db24a98ae, dictionary.bin; the rest is RFC 7932's.
-- | brotli's constant data (RFC 7932), as strings: read in place, never copied.
--
-- `words4` to `words24`: the static dictionary's words of each length, one after another, then
-- eight spaces (appendix A; from google/brotli, copyright the Brotli Authors, under
-- brotli/LICENSE.brotli). A string holds UTF-8 only: a byte that is not is written as 7F, which
-- the dictionary does not use, and `lost` has the true ones in order, each as its word's length
-- less 4 (one digit), its place among the words of that length (five digits), and its value
-- (three digits).
--
-- `transforms`: appendix B, 16 bytes each: the prefix's length, the prefix in five, the transform
-- (I none; F, A ferment the first character, all; a to i leave out the first 1 to 9 bytes; r to z
-- the last 1 to 9), the suffix's length, the suffix in eight.
--
-- `contexts`: 7.1's context for each of the four modes, 512 bytes a mode: what the last byte
-- gives, then what the byte before it gives.
''')
    print('export ' + ', '.join(f'words{n}' for n in range(4, 25)) + ', lost, transforms, contexts')
    at, lost = 0, []
    for n in range(4, 25):
        size = n << NDBITS[n]
        text, gone = valid(words[at:at + size])
        lost += [f'{n - 4}{i:05d}{b:03d}' for i, b in gone]
        print(f'\nwords{n}: String\nwords{n} = {literal(text + b" " * PAD)}')
        at += size
    print(f'\nlost: String\nlost = "{"".join(lost)}"')
    print(f'\ntransforms: String\ntransforms = {literal(transforms())}')
    print(f'\ncontexts: String\ncontexts = {literal(contexts())}')


if __name__ == '__main__':
    main()
