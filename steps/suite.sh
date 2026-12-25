# The test suite built by Stage 3, the compiler users install, and run (port.json, steps "test" and "stage3";
# steps/stage3.sh is the build the other steps share). First argument: the optimisation level, 2.
set -o pipefail
# Snappy's false programs still say what its modules do, but for their one fault.
python3 -I proofs/snappy_false.py --check || exit 1
CINCH_SHARED_CACHE="$CINCH_STAGE3_CACHE" "$CINCH_PROJECT" --stage "$CINCH_STAGE3" --root . \
  --out "$PORT_CACHE/programs" --opt "${1:-2}" main.cinch --run 2>&1 | tail -30
