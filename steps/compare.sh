# The five codecs against their Rust crates and Python packages in one Stage 3 process (README,
# "Speed"): each Silesia file compressed once per codec by its reference library
# (triage/make.py), compare.cinch built with both routes, then bench/compare.py, which writes
# the run's record to PORT_OUT for the driver to bring back into bench/results/ (port.json, step
# "compare"). The files are English text, XML and a medical image, which compress about 2.6, 8 and
# 1.4 times with zlib. Arguments go to compare.py: `--launches N` and `--rounds N` make a shorter
# trial, whose record stays preliminary.
set -eo pipefail
. steps/stage3.sh
files=$(python3 -I triage/make.py "$PORT_SRC/silesia/files" "$PORT_CACHE/triage-data" dickens xml x-ray)
stage3 compare.cinch
python3 -I bench/compare.py "$PORT_CACHE/programs/compare" --files "$files" --record "$PORT_OUT/record.json" \
  --machine "$PORT_MACHINE" ${PORT_HOST:+--host "$PORT_HOST"} --compiler-tree "$CINCH_STAGE3_TREE" \
  --patches "$CINCH_PATCHES" --port-commit "$PORT_COMMIT" --opt 2 --lto thin "$@"
