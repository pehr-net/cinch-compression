# The conformance cases over Snappy with each removal in a list made, one at a time
# (snappy/guards_conformance.py; port.json, step "snappy-guards"). Arguments: the list, the part (2/4).
set -eo pipefail
python3 -I snappy/guards_conformance.py "$1" "$(ls -d "$PORT_SRC"/snappy-*)/testdata" "$PORT_OUT/result.json" "${2:-1/1}"
