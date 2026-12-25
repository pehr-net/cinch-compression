# snappy/cli judged by libsnappy through Python (snappy/conformance.py), with google/snappy's own
# test files read at the pin. The result goes to $PORT_OUT/result.json for the driver to bring
# back as conformance/snappy/result.json (port.json, step "snappy-conformance").
set -eo pipefail
. steps/stage3.sh
stage3 snappy/cli.cinch
python3 -I snappy/conformance.py "$PORT_CACHE/programs/cli" "$(ls -d "$PORT_SRC"/snappy-*)/testdata" \
  "$PORT_SRC/silesia/files" "$PORT_CACHE/snappy-conformance" --result "$PORT_OUT/result.json"
