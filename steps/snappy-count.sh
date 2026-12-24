# Instructions a byte, counted by callgrind, for Snappy's block format in this repository, the
# snap crate and libsnappy (through python-snappy): snappy/count run once less a run of none, on
# four Silesia files, both directions, every library decompressing libsnappy's block. A count
# needs no timing window. Prints a table; argument 1 names one file to count alone.
# (port.json, step "snappy-count")
set -eo pipefail
. steps/stage3.sh
stage3 snappy/count.cinch
W=$PORT_CACHE/snappy-count; rm -rf "${W:?}"; mkdir -p "$W"
files=${1:-dickens xml x-ray ooffice}
for f in $files; do
  python3 -I -c 'import sys, snappy; open(sys.argv[2], "wb").write(snappy.compress(open(sys.argv[1], "rb").read()))' "$PORT_SRC/silesia/files/$f" "$W/$f.sz"
done
one() { # library direction input n: "instructions answer"
  local cg=$W/cg.$1.$2.$(basename "$3").$4 answer
  answer=$(valgrind --tool=callgrind --callgrind-out-file="$cg" "$PORT_CACHE/programs/count" "$1" "$2" "$3" "$4" 2> "$cg.log") || { echo "0 failed"; return; }
  echo "$(sed -n 's/.*Collected : *//p' "$cg.log") $answer"
}
printf '%-10s %-10s %-10s %14s %8s %12s\n' file direction library instructions a_byte bytes_out
for f in $files; do
  raw=$(stat -c %s "$PORT_SRC/silesia/files/$f")
  for way in compress decompress; do
    input=$PORT_SRC/silesia/files/$f; [ $way = compress ] || input=$W/$f.sz
    for lib in port snap libsnappy; do
      read -r base _ < <(one $lib $way "$input" 0); read -r full answer < <(one $lib $way "$input" 1)
      n=$((full - base))
      printf '%-10s %-10s %-10s %14d %8s %12s\n' "$f" $way $lib $n "$(awk "BEGIN{printf \"%.2f\", $n/$raw}")" "$answer"
    done
  done
done
