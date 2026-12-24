# The Silesia corpus at its pin (the zip checked against its SHA-256, then unpacked), each git
# upstream at its pinned commit with its licence file printed, and the crates
# routes/crates/Cargo.lock names; nothing downloaded is run (port.json, step "fetch").
set -eo pipefail
python3 -I steps/fetch.py "$PORT_SRC"
cargo fetch --locked --quiet --manifest-path routes/crates/Cargo.toml 2>&1
cargo fetch --locked --quiet --manifest-path lz4/judge/Cargo.toml 2>&1
