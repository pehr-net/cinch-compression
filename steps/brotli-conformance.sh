# brotli/cli judged by google/brotli's decoder and by Mark Adler's yeast, two decoders sharing no
# code (brotli/conformance.py), each built here from its pinned source (upstream.json). The result
# goes to $PORT_OUT/result.json for the driver to bring back as conformance/brotli/result.json
# (port.json, step "brotli-conformance").
set -eo pipefail
. steps/stage3.sh
stage3 brotli/cli.cinch
google=$(ls -d "$PORT_SRC"/brotli-*)
adler=$(ls -d "$PORT_SRC"/yeast-*)
judge=$PORT_CACHE/brotli-judge-$(git -C "$google" rev-parse --short HEAD)-$(git -C "$adler" rev-parse --short HEAD)
if [ ! -f "$judge/built" ]; then
  mkdir -p "$judge"
  cc -O2 -fPIC -shared -I "$google/c/include" -o "$judge/libbrotli.so" "$google"/c/{common,dec,enc}/*.c -lm
  cc -O2 -fPIC -shared -o "$judge/libyeast.so" "$adler"/{yeast,try}.c -lpthread
  cc -O2 -c -o "$judge/huff.o" "$adler/huff.c"
  cc -O2 -c -o "$judge/flatten.o" "$adler/flatten.c"
  c++ -O2 -std=c++11 -include brotli/brogen.h -o "$judge/brogen" "$adler/brogen.cc" "$judge/huff.o" "$judge/flatten.o"
  touch "$judge/built"
fi
python3 -I brotli/conformance.py "$PORT_CACHE/programs/cli" "$judge" "$google" "$adler" \
  "$PORT_SRC/silesia/files" "$PORT_CACHE/brotli-conformance" --result "$PORT_OUT/result.json" "$@"
