#!/usr/bin/env bash
# Setup ChargePilot backend development environment.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "=== ChargePilot Project Setup ==="

python3.12 -c \
    "import sys; assert sys.version_info[:2] == (3, 12)"

python3.12 -m venv .venv

source .venv/bin/activate

python scripts/dependencies.py install backend

if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env — please configure your environment."
fi

mkdir -p data

echo "Setup complete."
echo "Activate environment: source .venv/bin/activate"
echo "Follow README.md Quick Start to migrate PostgreSQL, seed catalogs and accounts, and start Showcase on loopback."
echo "For tests, use the separate postgres-test profile and set TEST_DATABASE_URL."
