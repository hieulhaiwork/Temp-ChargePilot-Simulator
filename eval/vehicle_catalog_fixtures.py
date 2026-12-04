"""Explicit historical/test inputs. Product composition obtains its snapshot from PostgreSQL."""

from pathlib import Path

import yaml

from src.models.charging import VehicleSpec
from src.services.vehicle_catalog import CatalogSnapshot

ROOT = Path(__file__).resolve().parents[1]
HISTORICAL_CATALOG = ROOT / "config" / "vehicles.yaml"
DEMO_FIXTURE = ROOT / "tests" / "fixtures" / "catalog" / "demo-60.v1.yaml"


def historical_catalog(*, synthetic: bool = False) -> CatalogSnapshot:
    historical = yaml.safe_load(HISTORICAL_CATALOG.read_text(encoding="utf-8"))["vehicles"]
    if synthetic:
        historical.append(yaml.safe_load(DEMO_FIXTURE.read_text(encoding="utf-8")))
    return CatalogSnapshot(VehicleSpec.model_validate(item) for item in historical)


def historical_tariff():
    from src.models.station import Tariff

    return Tariff.model_validate(yaml.safe_load((ROOT / "config" / "tariff.yaml").read_text(encoding="utf-8")))
