# The instructions one LZ4 block call takes, ours beside lz4_flex's and liblz4's, by callgrind on
# whole Silesia files: a count, so the machine's other work does not change it (lz4/count.py).
set -eo pipefail
. steps/stage3.sh
stage3 lz4/count.cinch
echo "Stage 3: $CINCH_STAGE3"
src=$(ls -d "$PORT_SRC"/lz4-v*)
judge=$PORT_CACHE/lz4-judge-$(git -C "$src" rev-parse --short HEAD)
mkdir -p "$judge"
[ -e "$judge/liblz4.so" ] || cc -O2 -fPIC -shared -o "$judge/liblz4.so" "$src"/lib/*.c
cc -O3 -I "$src/lib" -o "$judge/count" lz4/judge/count.c "$src/lib/lz4.c"
cargo build --release --locked --offline --quiet --manifest-path lz4/judge/Cargo.toml --target-dir "$judge/target"
if [ -n "$1" ]; then
  # Where ours go: argument 1 a Silesia file, 2 compress or decompress.
  cd "$PORT_CACHE/lz4-count"
  file=$1.block; [ "$2" = compress ] && file=$PORT_SRC/silesia/files/$1
  valgrind --tool=callgrind --dump-instr=yes --callgrind-out-file=profile "$PORT_CACHE/programs/count" "$2" 1 "$file" 2>&1 | grep Collected
  callgrind_annotate --threshold=97 profile | cut -c1-200 | sed -n 1,60p
  objdump -d --no-show-raw-insn "$PORT_CACHE/programs/count" > dump
  callgrind_annotate --threshold=90 profile | grep -o '???:[^ ]*' | cut -c5- | head -4 | while read -r f; do
    awk -v f="<$f>:" '$2 == f {on = 1} on {print} on && /^$/ {exit}' dump | head -"${3:-150}"
  done
  exit
fi
python3 -I lz4/count.py "$PORT_CACHE/programs/count" "$judge/target/release/lz4-judge" "$judge/count" \
  "$judge/liblz4.so" "$PORT_SRC/silesia/files" "$PORT_CACHE/lz4-count"
