# All five codecs' conformance, one after another in one build directory, then the test suite: one
# place in a build queue instead of six. Each result goes to $PORT_OUT/CODEC.json, for the driver to
# bring back as conformance/CODEC/result.json (port.json, step "all-conformance"). A codec that fails
# stops nothing after it; the step fails at the end.
set -eo pipefail
failed=()
for codec in deflate zstd lz4 snappy bzip2; do
  script=steps/$codec-conformance.sh
  [ "$codec" = deflate ] && script=steps/conformance.sh
  mkdir -p "$PORT_OUT/$codec"
  echo "== $codec"
  PORT_OUT="$PORT_OUT/$codec" bash "$script" || failed+=("$codec")
  if [ -e "$PORT_OUT/$codec/result.json" ]; then mv "$PORT_OUT/$codec/result.json" "$PORT_OUT/$codec.json"; fi
done
echo "== suite"
bash steps/suite.sh || failed+=(suite)
[ ${#failed[@]} = 0 ] || { echo "failed: ${failed[*]}"; exit 1; }
