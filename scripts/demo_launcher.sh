#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

valid() {
    [[ -x "$1" ]] && "$1" -c 'from scripts.dependencies import check_venv; check_venv()' >/dev/null 2>&1
}

run_launcher() {
    local candidate="$1"; shift
    if ! valid "$candidate"; then
        echo 'Cần virtual environment Python 3.12 độc lập (không system-site-packages).' >&2
        exit 1
    fi
    if ! "$candidate" -c 'import scripts.launcher.controller' >/dev/null 2>&1; then
        echo "Launcher thiếu dependency tối thiểu tại $candidate." >&2
        if [[ ! -t 0 ]]; then
            echo 'Chạy scripts/dependencies.py install backend bằng Python của venv này rồi thử lại.' >&2
            exit 1
        fi
        read -r -p 'Cài dependency backend theo requirements.txt vào venv này? [y/N] ' answer
        case "$answer" in y|Y|yes|YES) "$candidate" scripts/dependencies.py install backend ;; *) exit 1 ;; esac
    fi
    exec "$candidate" scripts/demo_launcher.py "$@"
}

if [[ -n "${DEMO_LAUNCHER_PYTHON:-}" ]]; then
    run_launcher "$DEMO_LAUNCHER_PYTHON" "$@"
fi

if [[ -n "${VIRTUAL_ENV:-}" ]]; then
    candidate="$VIRTUAL_ENV/bin/python"
    if valid "$candidate" && "$candidate" scripts/dependencies.py check backend >/dev/null 2>&1; then
        run_launcher "$candidate" "$@"
    fi
    echo 'Venv đang activate chưa đạt profile backend; không tự cài vào môi trường này. Có thể chỉ định DEMO_LAUNCHER_PYTHON.' >&2
fi

for candidate in .venv/bin/python .local/g72-backend/bin/python; do
    if valid "$candidate"; then
        run_launcher "$candidate" "$@"
    fi
done

if [[ ! -e .venv && -t 0 ]] && command -v python3.12 >/dev/null; then
    read -r -p 'Chưa có backend venv. Tạo .venv bằng Python 3.12? [y/N] ' answer
    case "$answer" in y|Y|yes|YES)
        python3.12 -m venv .venv
        run_launcher .venv/bin/python "$@"
        ;;
    esac
fi

echo 'Cần backend venv Python 3.12. Xem Quick Start hoặc đặt DEMO_LAUNCHER_PYTHON.' >&2
exit 1
