"""Provision the vehicle and weekly tariff catalogs of an unused, migrated PostgreSQL checkpoint."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from src.models.station import WeeklyTariff  # noqa: E402
from src.services import repository  # noqa: E402
from src.services.vehicle_catalog import VehicleDefinition  # noqa: E402

DEFAULT_MANIFEST = ROOT / "config" / "seeds" / "vehicle_models.v1.yaml"
DEFAULT_TARIFF_MANIFEST = ROOT / "config" / "seeds" / "tariffs.v1.yaml"


def load_tariff_manifest(path: Path = DEFAULT_TARIFF_MANIFEST) -> WeeklyTariff:
    return WeeklyTariff.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_manifest(path: Path = DEFAULT_MANIFEST) -> list[VehicleDefinition]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"vehicles"} or not isinstance(data["vehicles"], list):
        raise ValueError("Vehicle manifest must contain a vehicles list")
    return [VehicleDefinition.model_validate(item).validate_revision() for item in data["vehicles"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--tariff-manifest", type=Path, default=DEFAULT_TARIFF_MANIFEST)
    parser.add_argument("--only", choices=("vehicles", "tariff"), help="Seed only the missing catalog component")
    args = parser.parse_args()
    url = os.environ.get("DATABASE_URL")
    if not url:
        parser.error("Export the explicit local checkpoint DATABASE_URL in this shell")
    try:
        models = load_manifest(args.manifest) if args.only != "tariff" else None
        tariff = load_tariff_manifest(args.tariff_manifest) if args.only != "vehicles" else None
        messages = []
        if models is not None:
            inserted, digest = repository.seed_vehicle_catalog(url, models)
            messages.append(f"vehicles={len(models)} inserted={inserted} digest={digest}")
        if tariff is not None:
            inserted, digest = repository.publish_tariff_version(url, tariff)
            messages.append(
                f"tariff={tariff.version} inserted={inserted} periods={len(tariff.periods)} digest={digest}"
            )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        # Do not print parser excerpts, URLs, or arbitrary input values.
        print(
            f"Catalog seed rejected ({type(exc).__name__}). Check manifest, role, migration and unused DB.",
            file=sys.stderr,
        )
        return 1
    print("\n".join(messages))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
