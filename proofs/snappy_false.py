"""Write proofs/false/snappy-*, each the module's own functions with one fault put in.

    python3 proofs/snappy_false.py           # writes the programs
    python3 proofs/snappy_false.py --check   # exits 1 when one differs from what it would write
    python3 proofs/snappy_false.py --twins DIR   # writes each without its fault, to be accepted

A false program here is a list of functions copied from the module as they stand, with one piece
of text changed, and a `main` that calls the one changed. Its twin is the same program with the
text as the module has it, which must build: then a refusal is for the fault and nothing else.
The effects programs are written by hand.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BYTES, MATCH, BLOCK, COMPRESS = 'common/bytes.cinch', 'common/match.cinch', 'snappy/block.cinch', 'snappy/compress.cinch'
WORDS = """  let b = new 32 in
  let c = new 32 in
  if 16 <= len b && 16 <= len c then
    let sl = len b - 16 in
    let ol = len c - 16 in
"""
DECODES = ['word-tail', 'tag-word', 'done', 'truncated', 'bad-offset', 'too-long', 'too-short', 'copy-back', 'elements']
SCANS = ['hash', 'word-put', 'emit-literal', 'emit-short', 'emit-copy', 'word-at', 'held-to', 'scan']

# path: (module, functions, the one changed, its text, the text put in, what is wrong, main)
PROGRAMS = {
    'bounds/copy-wide': (
        MATCH, ['copy-bytes', 'copy-wide'], 'copy-wide', 'ol + 16 <= len out', 'ol + 15 <= len out',
        'its last 16-byte position is one too far, so the last store may end a byte past the buffer',
        WORDS + '    let _ = copy-wide c ol (to-i64 ol) 0 b sl (to-i64 sl) 0 16 in 0\n  else 1'),
    'bounds/widen-source': (
        MATCH, ['copy-bytes', 'copy-words', 'widen'], 'widen', 'if 0 <= s && s <= olim', 'if s <= olim',
        'a match that starts before the buffer is read there',
        WORDS + '    let _ = widen c ol (to-i64 ol) 0 (-1) 4 in 0\n  else 1'),
    'bounds/tag-load': (
        BLOCK, ['word-tail', 'tag-word'], 'tag-word', 'ip <= slim', 'ip < len-i64 src',
        'the word at the last elements runs past the input',
        WORDS + '    if tag-word b sl (to-i64 sl) 30 == 0 then 0 else 1\n  else 1'),
    'bounds/byte-put': (
        BYTES, ['byte-put'], 'byte-put', 'i < len-i64 b', 'i <= len-i64 b',
        'a byte may be written one past the end', '  let _ = byte-put (new 16) 16 1 in 0'),
    'bounds/hash-entry': (
        BYTES, ['last4', 'load4'], 'load4', 'l + 4 <= len-i64 b', 'l < len-i64 b',
        'the last three bytes of an entry may fall past the table',
        '  let t = new 16 in\n  if load4 t (last4 t) 14 == 0 then 0 else 1'),
    'no-fault/claimed-length': (
        BLOCK, ['output-for'], 'output-for', '(0 <= n, n <= limit)', '(n <= limit)',
        'a negative length reaches nat/from-i64', '  if len-i64 (output-for 100 9) == 9 then 0 else 1'),
    'no-fault/copy-length': (
        MATCH, ['copy-run'], 'copy-run', ' && 0 <= n then', ' then',
        'a negative length reaches nat/from-i64', '  let _ = copy-run (new 16) 0 (new 16) 0 8 in 0'),
    'no-fault/table-subtraction': (
        BYTES, ['last4'], 'last4', 'if 4 <= n then', 'if 0 <= n then',
        'on a table under four bytes the Nat subtraction goes below zero', '  if last4 (new 16) == 12 then 0 else 1'),
    'terminates/elements': (
        BLOCK, DECODES, 'elements', 'if next <= ip || sn < next then truncated\n      else if on < end', 'if sn < next then truncated\n      else if on < end',
        'a literal whose length wraps may step back',
        WORDS + '    if elements b sl (to-i64 sl) 0 c ol (to-i64 ol) 0 0 0 0 == 0 then 0 else 1\n  else 1'),
    'terminates/scan-step': (
        COMPRESS, SCANS, 'scan', 'if next <= ip then op\n      else\n        let more', 'let more',
        'a step of 0 stays where it is',
        WORDS + '    let t = new 65536 in\n    let _ = scan b sl (to-i64 sl) 0 32 16 t (last4 t) c ol (to-i64 ol) 0 0 0 32 in 0\n  else 1'),
    'terminates/widen-gap': (
        MATCH, ['copy-bytes', 'copy-words', 'widen'], 'widen', '0 < n && 1 <= gap', '0 < n',
        'a distance of 0 copies nothing further each time',
        WORDS + '    let _ = widen c ol (to-i64 ol) 8 4 4 in 0\n  else 1'),
    'match-source/before-block': (
        BLOCK, DECODES, 'elements', 's < lo || ', '',
        'a match may start before the output of its block',
        WORDS + '    if elements b sl (to-i64 sl) 0 c ol (to-i64 ol) 8 8 0 8 == 0 then 0 else 1\n  else 1'),
    'match-source/distance-zero': (
        BLOCK, DECODES, 'elements', ' || op <= s', '',
        'a match may start where it writes, on bytes no element has made',
        WORDS + '    if elements b sl (to-i64 sl) 0 c ol (to-i64 ol) 8 8 0 8 == 0 then 0 else 1\n  else 1'),
    'bounded-output/limit-ignored': (
        BLOCK, ['output-for'], 'output-for', '(0 <= n, n <= limit)', '(0 <= n)',
        'a length past the limit is allocated', '  if len-i64 (output-for 9 9) == 9 then 0 else 1'),
    'bounded-output/limit-unchecked': (
        BLOCK, ['decompress-limit'], 'decompress-limit', '    else if limit < n then Err SnappyLimit\n', '',
        'the length a block states is not compared with the limit',
        '  case decompress-limit 4 (new 1) of\n    Ok _ -> 0\n    Err _ -> 1'),
}
NAME = r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*'


def declaration(text, name):
    """Function `name` of a module: its hints, its type and its body, comments left behind."""
    found = re.search(rf'^((?:#\[.*\]\n)*){name}: .*\n(?:{name}\b.*\n)(?:[ ].*\n)*', text, re.MULTILINE)
    return found[0]


def names(text):
    code = '\n'.join(line.split('--')[0] for line in text.split('\n'))
    return set(re.findall(NAME, re.sub(r'"[^"]*"', '""', code)))


def imports(text, module, used):
    """The module's imports cut to the names `used`, and the names it exports itself."""
    own = names(' '.join(re.findall(r'^export (.*)$', text, re.MULTILINE)))
    offered = [(m, re.findall(NAME, body)) for m, body in re.findall(r'^import ([\w/-]+) \(([^)]*)\)', text, re.MULTILINE)]
    offered.append((module.removesuffix('.cinch'), sorted(own | {'SnappyCorrupt', 'SnappyLimit', 'SnappyTruncated'}) if module == BLOCK else []))
    offered += [('data/bytes', ['len', 'len-i64', 'new']), ('data/nat', ['to-i64']), ('common/bytes', ['last4'])]
    taken = {}
    for home, some in offered:
        for name in some:
            if name in used and not any(name in t for t in taken.values()):
                taken.setdefault(home, set()).add(name)
    out = ''
    for home in sorted(taken):
        line = f'import {home} ({", ".join(sorted(taken[home]))})'
        if len(line) > 100:
            rows, row = [], ' '
            for name in sorted(taken[home]):
                if len(row) + len(name) + 2 > 97:
                    rows.append(row)
                    row = ' '
                row += f' {name},'
            line = f'import {home} (\n' + '\n'.join([*rows, row]).rstrip(',') + ')'
        out += line + '\n'
    return out


def program(path, fault_in=True):
    module, wanted, changed, old, new, fault, main = PROGRAMS[path]
    text = (ROOT / module).read_text()
    parts = {name: declaration(text, name) for name in wanted}
    if parts[changed].count(old) != 1:
        sys.exit(f'{path}: {module} {changed} holds the text to change {parts[changed].count(old)} times')
    if fault_in:
        parts[changed] = parts[changed].replace(old, new)
    body = '\n'.join(parts.values()) + f'\nmain: [IO] Int\nmain =\n{main}\n'
    used = names(body) - set(wanted)
    head = f"-- | False {path.split('/')[0]}: {module}'s `{changed}` with one fault:\n-- {fault}.\n-- Written by proofs/snappy_false.py.\n"
    return head + imports(text, module, used) + '\n' + body


def main():
    if sys.argv[1:2] == ['--twins']:
        for path in PROGRAMS:
            (Path(sys.argv[2]) / (path.replace('/', '-') + '.cinch')).write_text(program(path, fault_in=False))
        return
    stale = []
    for path in PROGRAMS:
        folder, name = path.split('/')
        file = ROOT / f'proofs/false/snappy-{folder}/{name}.cinch'
        made = program(path)
        if not file.exists() or file.read_text() != made:
            stale.append(str(file.relative_to(ROOT)))
            if '--check' not in sys.argv[1:]:
                file.write_text(made)
    print('\n'.join(stale) or 'every program is as written')
    sys.exit(1 if stale and '--check' in sys.argv[1:] else 0)


if __name__ == '__main__':
    main()
