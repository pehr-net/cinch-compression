# The standalone reproductions of the standard-library faults (triage/repro-zstd.cinch,
# triage/repro-zlib.cinch), built as upstream's README builds a program, `cinch build FILE -o
# OUT`, by the `cinch` binary $2 (default $CINCH, ours; give a stock build's, such as its
# build/bootstrap/stage0/cinch, to check upstream's), and shrunk by triage/repro_scan.py. $1 is
# zstd or zlib (port.json, step "repro").
set -eo pipefail
kind=$1 cinch=${2:-$CINCH} out="$PORT_CACHE/repro"
mkdir -p "$out"
echo "compiler: $cinch ($("$cinch" version 2>&1 | head -1))"
"$cinch" build "triage/repro-$kind.cinch" -o "$out/repro-$kind" 2>&1 | tail -5
[ -x "$out/repro-$kind" ] || { echo "repro-$kind: build failed"; exit 1; }
if [ "$kind" = zstd ]; then
  x="$PORT_SRC/silesia/files/xml"
  head -c 321778 "$x" | tail -c 290792 > "$out/xml-30986-290792.bin"
  "$out/repro-zstd" "$out/xml-30986-290792.bin" "$out/xml-30986-290792.zst"
  echo "xml[30986:321778] at level 3: $(zstd -t -q "$out/xml-30986-290792.zst" 2>&1 && echo accepted)"
  python3 -I triage/repro_scan.py zstd "$out/repro-zstd" "$x" "$out"
else
  python3 -I triage/repro_scan.py zlib "$out/repro-zlib" "$out"
fi
