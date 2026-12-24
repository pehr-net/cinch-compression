# Sourced by the other steps: `stage3 ENTRY [cinch-project arguments]` builds ENTRY with Stage 3
# at --opt 2 into $PORT_CACHE/programs, its `crates` and `pypi` imports bridged from
# routes/crates (cinch-bindings' project/, laid over the tree as a source, holds the route).
stage3() {
  local entry=$1; shift
  CINCH_SHARED_CACHE="$CINCH_STAGE3_CACHE" "$CINCH_PROJECT" --stage "$CINCH_STAGE3" --root . \
    --out "$PORT_CACHE/programs" --opt 2 --route imports --crates routes/crates "$entry" "$@" 2>&1 | tail -15
  [ -x "$PORT_CACHE/programs/$(basename "$entry" .cinch)" ] || { echo "$entry: build failed"; return 1; }
}
