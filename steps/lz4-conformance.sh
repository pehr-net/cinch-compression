# lz4/cli judged by liblz4 and lz4_flex at their pins (lz4/conformance.py): the library is built
# here from the pinned source, the crate through lz4/judge. The result goes to
# $PORT_OUT/result.json for the driver to bring back as conformance/lz4/result.json (port.json,
# step "lz4-conformance").
set -eo pipefail
. steps/stage3.sh
stage3 lz4/cli.cinch
src=$(ls -d "$PORT_SRC"/lz4-v*)
judge=$PORT_CACHE/lz4-judge-$(git -C "$src" rev-parse --short HEAD)
mkdir -p "$judge"
[ -e "$judge/liblz4.so" ] || cc -O2 -fPIC -shared -o "$judge/liblz4.so" "$src"/lib/*.c
cargo build --release --locked --offline --quiet --manifest-path lz4/judge/Cargo.toml --target-dir "$judge/target"
python3 -I lz4/conformance.py "$PORT_CACHE/programs/cli" "$judge/liblz4.so" "$judge/target/release/lz4-judge" \
  "$src/tests/data" "$PORT_SRC/silesia/files" "$PORT_CACHE/lz4-conformance" --result "$PORT_OUT/result.json"
