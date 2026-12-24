"""Fetch every upstream in upstream.json into PORT_SRC at its pin (steps/fetch.sh).

An archive upstream (`url`, `sha256`) is downloaded, checked and unpacked into
PORT_SRC/NAME/files once; a git upstream (`repo`, `commit`) is fetched as that commit alone into
PORT_SRC/NAME-TAG, and its licence file printed so the pin's licence is read at the pin.
"""

import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path


def git(*args):
    subprocess.run(['git', *args], check=True)  # noqa: S603, S607


def archive(name, u, src):
    dest = src / name
    if (dest / '.fetched').exists():
        return
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    zipped = dest / 'archive.zip'
    with urllib.request.urlopen(u['url']) as r, zipped.open('wb') as f:  # noqa: S310 -- the pinned URL
        shutil.copyfileobj(r, f)
    got = hashlib.sha256(zipped.read_bytes()).hexdigest()
    if got != u['sha256']:
        sys.exit(f'{name}: SHA-256 {got}, pinned {u["sha256"]}')
    with zipfile.ZipFile(zipped) as z:
        z.extractall(dest / 'files')
    zipped.unlink()
    (dest / '.fetched').touch()


def repository(name, u, src):
    dest = src / f'{name}-{u["tag"]}'
    head = subprocess.run(['git', '-C', str(dest), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=False)  # noqa: S603, S607
    if head.stdout.strip() != u['commit']:
        shutil.rmtree(dest, ignore_errors=True)
        git('init', '-q', str(dest))
        git('-C', str(dest), 'fetch', '-q', '--depth', '1', u['repo'], u['commit'])
        git('-C', str(dest), 'checkout', '-q', '--detach', 'FETCH_HEAD')
    print(f'{name} {u["commit"]}')
    for lic in sorted([*dest.glob('LICENSE*'), *dest.glob('COPYING*')]):
        print(f'== {lic.name}')
        print(''.join(lic.read_text(errors='replace').splitlines(keepends=True)[:30]))


def main():
    src = Path(sys.argv[1])
    for name, u in json.loads(Path('upstream.json').read_text())['upstreams'].items():
        (repository if u.get('repo') else archive)(name, u, src)
    print('silesia files:', ' '.join(sorted(p.name for p in (src / 'silesia' / 'files').iterdir())))


if __name__ == '__main__':
    main()
