# zstd/cli judged by libzstd at its pin (zstd/conformance.py): the library and its frame
# generator, tests/decodecorpus.c, are built here from the pinned source. The result goes to
# $PORT_OUT/result.json for the driver to bring back as conformance/zstd/result.json (port.json,
# step "zstd-conformance").
set -eo pipefail
. steps/stage3.sh
stage3 zstd/cli.cinch
src=$(ls -d "$PORT_SRC"/zstd-v*)
judge=$PORT_CACHE/zstd-judge-portable-$(git -C "$src" rev-parse --short HEAD)
# HUF_DISABLE_FAST_DECODE: the fast literal loop does not check that a stream ends where it
# should, as RFC 8878 section 4.2.2 requires; libzstd's portable loop does.
if [ ! -x "$judge/decodecorpus" ]; then
  mkdir -p "$judge/obj"
  # decodecorpus.c includes zstd_compress.c itself, so it links every other object.
  ls "$src"/lib/{common,compress,decompress,dictBuilder}/*.c "$src"/lib/decompress/*.S |
    (cd "$judge/obj" && xargs -P 4 -n 4 cc -O2 -fPIC -DHUF_DISABLE_FAST_DECODE -c)
  cc -shared -o "$judge/libzstd.so" "$judge"/obj/*.o
  mapfile -t rest < <(ls "$judge"/obj/*.o | grep -v '/zstd_compress\.o$')
  cc -O2 -w -I "$src/lib" -I "$src/lib/common" -I "$src/lib/compress" -I "$src/lib/dictBuilder" -I "$src/programs" \
    -o "$judge/decodecorpus" "$src/tests/decodecorpus.c" "$src/programs/util.c" "$src/programs/timefn.c" "${rest[@]}" -lm
fi
python3 -I zstd/conformance.py "$PORT_CACHE/programs/cli" "$judge" "$src/tests" \
  "$PORT_SRC/silesia/files" "$PORT_CACHE/zstd-conformance" --result "$PORT_OUT/result.json" "$@"
