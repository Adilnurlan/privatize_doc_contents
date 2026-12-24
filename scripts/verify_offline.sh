#!/bin/sh
# Check with the operating system's help that the engine does not use the network
# (ADR 0024): the engine runs in macOS's sandbox with the desktop application's profile.
#
#     scripts/verify_offline.sh [--app "PATH/Privacy Engine.app"] [--quick] [--report FILE]
#
# Run it from the project folder after `uv sync`; it uses the virtual environment as it
# is (no `uv run`, which may sync packages over the network). With --app the engine is
# the one packaged in that application (ADR 0027); the check itself still runs from the
# virtual environment, outside the sandbox.
set -eu
cd "$(dirname "$0")/.."
if [ "$(uname -s)" != "Darwin" ] || [ ! -x /usr/bin/sandbox-exec ]; then
    echo "verify_offline needs macOS's sandbox-exec." >&2
    exit 2
fi
if [ ! -x .venv/bin/python ]; then
    echo "No virtual environment: run \`uv sync\` first." >&2
    exit 2
fi
engine_python=.venv/bin/python
if [ "${1:-}" = "--app" ]; then
    engine_python="${2:?--app needs the path of the application}/Contents/Resources/engine/bin/python3"
    shift 2
fi
exec .venv/bin/python -I scripts/verify_offline.py --engine-python "$engine_python" "$@"
