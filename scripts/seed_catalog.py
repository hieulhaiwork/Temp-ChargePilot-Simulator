"""Provision the vehicle catalog of an unused, migrated PostgreSQL checkpoint."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from src.services import repository  # noqa: E402
from src.services.vehicle_catalog import VehicleDefinition  # noqa: E402

DEFAULT_MANIFEST = ROOT / "config" / "seeds" / "vehicle_models.v1.yaml"


def load_manifest(path: Path = DEFAULT_MANIFEST) -> list[VehicleDefinition]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"vehicles"} or not isinstance(data["vehicles"], list):
        raise ValueError("Vehicle manifest must contain a vehicles list")
    return [VehicleDefinition.model_validate(item).validate_revision() for item in data["vehicles"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()
    url = os.environ.get("DATABASE_URL")
    if not url:
        parser.error("Export the explicit local checkpoint DATABASE_URL in this shell")
    try:
        models = load_manifest(args.manifest)
        inserted, digest = repository.seed_vehicle_catalog(url, models)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        # Do not print parser excerpts, URLs, or arbitrary input values.
        print(
            f"Vehicle catalog seed rejected ({type(exc).__name__}). Check manifest, role, migration and unused DB.",
            file=sys.stderr,
        )
        return 1
    print(f"vehicles={len(models)} inserted={inserted} digest={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
