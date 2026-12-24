# The triage: each Silesia file named (default dickens xml x-ray ooffice: English text, XML, a
# medical image and an executable, 30 MB together) compressed once per codec by its reference
# library (triage/make.py), triage.cinch built with both routes, and triage/run.py timing the
# standard library's codecs against the competitors; the record goes to $PORT_OUT/record.json
# for the driver to bring back into triage/results/ (port.json, step "triage").
set -eo pipefail
. steps/stage3.sh
names=${*:-dickens xml x-ray ooffice}
files=$(python3 -I triage/make.py "$PORT_SRC/silesia/files" "$PORT_CACHE/triage-data" $names)
stage3 triage/triage.cinch
python3 -I triage/run.py "$PORT_CACHE/programs/triage" --files "$files" --record "$PORT_OUT/record.json" \
  --machine "$PORT_MACHINE" --compiler-tree "$CINCH_STAGE3_TREE" --patches "$CINCH_PATCHES" \
  --port-commit "$PORT_COMMIT" --lock routes/crates/Cargo.lock --opt 2 --lto thin
