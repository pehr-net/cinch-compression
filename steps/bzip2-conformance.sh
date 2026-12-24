# bzip2/cli judged by libbzip2 at its pin (bzip2/conformance.py), built here from the pinned
# source. The result goes to $PORT_OUT/result.json for the driver to bring back as
# conformance/bzip2/result.json (port.json, step "bzip2-conformance").
set -eo pipefail
. steps/stage3.sh
stage3 bzip2/cli.cinch
src=$(ls -d "$PORT_SRC"/bzip2-*)
judge=$PORT_CACHE/bzip2-judge-$(git -C "$src" rev-parse --short HEAD)
if [ ! -x "$judge/bzip2" ]; then
  mkdir -p "$judge"
  lib=("$src"/{blocksort,huffman,crctable,randtable,compress,decompress,bzlib}.c)
  cc -O2 -fPIC -shared -o "$judge/libbz2.so" "${lib[@]}"
  cc -O2 -D_FILE_OFFSET_BITS=64 -o "$judge/bzip2" "$src/bzip2.c" "${lib[@]}"
fi
python3 -I bzip2/conformance.py "$PORT_CACHE/programs/cli" "$judge" "$src" \
  "$PORT_SRC/silesia/files" "$PORT_CACHE/bzip2-conformance" --result "$PORT_OUT/result.json" "$@"
