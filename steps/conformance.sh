# deflate/cli judged by zlib through Python (deflate/conformance.py): zlib's infcover vectors at
# the pin, and streams made from the corpus. The result goes to $PORT_OUT/result.json for the
# driver to bring back as conformance/result.json (port.json, step "conformance").
set -eo pipefail
. steps/stage3.sh
stage3 deflate/cli.cinch
python3 -I deflate/conformance.py "$PORT_CACHE/programs/cli" "$(ls -d "$PORT_SRC"/zlib-*)/test/infcover.c" \
  "$PORT_SRC/silesia/files" "$PORT_CACHE/conformance" --result "$PORT_OUT/result.json"
