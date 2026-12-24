# The grown-buffer leak, compared across runtimes (port.json, step "leak"): deflate/leak.cinch
# built by each Stage 3 named (directories holding its `cinch`; default ours), each MODE run on
# FILE twenty times, printing peak memory and CINCH_LEAK_CHECK's count.
# `leak FILE MODES STAGE3...`, MODES comma-separated.
set -o pipefail
file=$1 modes=$2; shift 2
[ $# -gt 0 ] || set -- "$CINCH_STAGE3"
for s in "$@"; do
  out="$PORT_CACHE/leak/$(echo "$s" | md5sum | cut -c1-8)"
  echo "== $s"
  CINCH_SHARED_CACHE="$CINCH_STAGE3_CACHE" "$CINCH_PROJECT" --stage "$s" --root . --out "$out" --opt 2 \
    --route imports --crates routes/crates deflate/leak.cinch 2>&1 | grep -v '^entry\|resident' | tail -4
  [ -x "$out/leak" ] || { echo "build failed"; continue; }
  for m in ${modes//,/ }; do
    /usr/bin/time -f "$m: %M KB peak" "$out/leak" "$m" "$file" >/dev/null
    CINCH_LEAK_CHECK=1 "$out/leak" "$m" "$file" 2>&1 >/dev/null | tail -1
  done
done
