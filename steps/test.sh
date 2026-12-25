# The test suite on the seed compiler: cinch run main.cinch, arguments added (port.json, step "test").
set -e
exec "$CINCH" run main.cinch "$@" 2>&1
