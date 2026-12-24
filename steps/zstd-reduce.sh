# Reduce Silesia file $1 to the smallest input whose standard-library Zstandard frame at level
# $2 libzstd or Python refuses (triage/zstd_reduce.py); the input and frame stay in
# $PORT_CACHE/zstd-reduce (port.json, step "zstd-reduce").
set -eo pipefail
. steps/stage3.sh
stage3 triage/zstd-frame.cinch
python3 -I triage/zstd_reduce.py "$PORT_CACHE/programs/zstd-frame" "$PORT_SRC/silesia/files/$1" "$2" "$PORT_CACHE/zstd-reduce"
