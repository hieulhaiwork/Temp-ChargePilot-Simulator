#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ -n "${DEMO_LAUNCHER_PYTHON:-}" ]]; then
    exec "$DEMO_LAUNCHER_PYTHON" scripts/demo_launcher.py "$@"
fi

for candidate in .local/g72-backend/bin/python .venv/bin/python; do
    if [[ -x "$candidate" ]] && "$candidate" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12) or sys.prefix == sys.base_prefix)' >/dev/null 2>&1; then
        exec "$candidate" scripts/demo_launcher.py "$@"
    fi
done

echo 'Cần backend venv Python 3.12. Xem Quick Start trong README hoặc đặt DEMO_LAUNCHER_PYTHON tới venv backend đã có.' >&2
exit 1
