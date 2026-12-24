# Build the program named by the first argument with Stage 3 and both routes, and run it with
# the rest (port.json, step "entry"), such as `entry -- deflate/probe.cinch FILE`.
set -eo pipefail
. steps/stage3.sh
entry=$1; shift
stage3 "$entry"
exec "$PORT_CACHE/programs/$(basename "$entry" .cinch)" "$@"
