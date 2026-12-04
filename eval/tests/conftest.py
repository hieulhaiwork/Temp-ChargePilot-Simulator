"""Supply historical vehicle inputs for the legacy evaluation regressions."""

import pytest

from eval.vehicle_catalog_fixtures import historical_catalog, historical_tariff
from src.services.catalog import tariff_fixture, vehicle_catalog_fixture


@pytest.fixture(autouse=True)
def historical_vehicle_input():
    with vehicle_catalog_fixture(historical_catalog()), tariff_fixture(historical_tariff()):
        yield
