"""config/*.yaml — nạp được, hợp lệ, và KHỚP fixture nền `mvp1` của ADR-010 / danh mục xe ADR-012.

Đổi tham số mô phỏng là quyết định sản phẩm: sửa PRD trước, rồi sửa YAML + test này (thứ tự ADR-003).
Thay 21/11/2026 (T1.10): trước đây khoá 8 × 7 kW / 35 kW / bước 15 phút của PRD v0.2 §1.
"""

from datetime import time

import pytest
from pydantic import ValidationError

from src.models.station import ChargerZone, SupplyMode, Tariff, TariffPeriod
from src.services import catalog
from tests.factories import load_4port_fixture


def test_station_config_matches_mvp1_fixture():
    cfg = load_4port_fixture()
    assert [(c.connector_id, c.cabinet_id, c.zone, c.max_power_kw) for c in cfg.connectors] == [
        ("AC-01-1", "AC-01", ChargerZone.AC, 11.0),
        ("AC-02-1", "AC-02", ChargerZone.AC, 11.0),
        ("DC-01-1", "DC-01", ChargerZone.DC, 60.0),
        ("DC-01-2", "DC-01", ChargerZone.DC, 60.0),
    ]
    assert [(c.cabinet_id, c.zone, c.output_limit_kw) for c in cfg.cabinets] == [
        ("AC-01", ChargerZone.AC, 11.0),
        ("AC-02", ChargerZone.AC, 11.0),
        ("DC-01", ChargerZone.DC, 120.0),  # cap vật lý của tủ DC, nhỏ hơn 2 × 60
    ]
    assert cfg.grid_input_limit_kw == 106.0
    assert cfg.power_limit_kw == 106.0  # alias một vòng
    assert cfg.zone_budgets_kw == {ChargerZone.AC: 22.0, ChargerZone.DC: 78.0}
    assert cfg.physical_zone_cap_kw == {ChargerZone.AC: 22.0, ChargerZone.DC: 120.0}  # contract simulator §3.1
    assert cfg.power_conversion_efficiency == 0.95
    assert cfg.default_charging_efficiency == 0.98
    assert cfg.supply_mode == SupplyMode.SHARED
    assert cfg.dc_unplug_delay_minutes == 5
    assert (cfg.step_minutes, cfg.horizon_hours) == (1, 24)
    assert cfg.nameplate_power_kw == 142.0
    assert cfg.layout is not None
    assert cfg.layout.orientation == "landscape"
    assert [b.bay_id for b in cfg.layout.bays] == ["B-A1", "B-A2", "B-D1", "B-D2"]
    # 22 + 78 = 100 kW đầu ra ⇒ ≈ 105,263 kW phía lưới, không vượt 106 kW.
    assert sum(cfg.zone_budgets_kw.values()) / cfg.power_conversion_efficiency == pytest.approx(105.263, abs=1e-3)


def test_vehicle_catalog_loads_and_every_vehicle_has_source():
    vehicles = catalog.load_vehicle_catalog()
    assert vehicles, "Danh mục xe rỗng"
    assert all(v.source.strip() for v in vehicles.values())


def test_vinfast_profiles_match_simulator_values():
    """Giá trị chép từ simulator v1.2 (dc_charging_models.resolve_dc_profile) — ADR-012."""
    vehicles = catalog.load_vehicle_catalog()
    got = {
        m: (vehicles[m].usable_capacity_kwh, vehicles[m].max_dc_kw, vehicles[m].dc_curve, vehicles[m].max_ac_power_kw)
        for m in ("VF3", "VF8_NEW_2026", "VF9_123")
    }
    assert got == {
        "VF3": (18.64, 24.0, "vf3_synthetic_v0_1", 11.0),
        "VF8_NEW_2026": (60.13, 100.0, "vf8_shape_proxy_v0_1", 11.0),
        "VF9_123": (123.0, 60.0, "simolin_2025_generic", 11.0),
    }
    assert "UNKNOWN" not in vehicles  # dung lượng do người dùng khai, không nằm trong danh mục chọn


def test_vinfast_provenance_is_per_field_and_honest():
    vehicles = catalog.load_vehicle_catalog()
    status = {m: {k: p.status for k, p in vehicles[m].provenance.items()} for m in ("VF3", "VF8_NEW_2026", "VF9_123")}
    assert status == {
        "VF3": {
            "usable_capacity_kwh": "oem_claim",
            "max_dc_kw": "oem_claim",
            "dc_curve": "synthetic",
            "max_ac_power_kw": "assumed",
        },
        "VF8_NEW_2026": {
            "usable_capacity_kwh": "oem_claim",
            "max_dc_kw": "oem_claim",
            "dc_curve": "proxy",
            "max_ac_power_kw": "assumed",
        },
        "VF9_123": {
            "usable_capacity_kwh": "oem_claim",
            "max_dc_kw": "assumed",
            "dc_curve": "proxy",
            "max_ac_power_kw": "assumed",
        },
    }
    # Không curve nào là số đo OEM; không xe nào được đánh dấu verified.
    assert not any(v.verified for v in vehicles.values())
    assert all(p.status != "verified" for v in vehicles.values() for p in v.provenance.values())


def test_unknown_vehicle_raises_specific_error():
    with pytest.raises(catalog.UnknownVehicleError):
        catalog.get_vehicle("KHONG-CO-XE-NAY")


def test_synthetic_vehicle_has_test_only_provenance(synthetic_vehicle_catalog):
    vehicle = catalog.get_vehicle("DEMO-60")
    assert (vehicle.usable_capacity_kwh, vehicle.max_ac_power_kw, vehicle.verified) == (60.0, 11.0, False)
    assert {field: entry.status for field, entry in vehicle.provenance.items()} == {
        "usable_capacity_kwh": "synthetic",
        "max_ac_power_kw": "synthetic",
    }


def test_product_catalog_excludes_synthetic_vehicle(product_vehicle_catalog):
    assert catalog.current_vehicle_catalog().run_id == product_vehicle_catalog[0].run_id
    with pytest.raises(catalog.UnknownVehicleError, match="DEMO-60"):
        catalog.get_vehicle("DEMO-60")


def test_tariff_covers_day_and_wraps_midnight(synthetic_tariff):
    assert synthetic_tariff.price_at(time(21, 59)) == 2000
    assert synthetic_tariff.price_at(time(22)) == 1200
    assert synthetic_tariff.price_at(time(0)) == 1200
    assert synthetic_tariff.price_at(time(3, 59)) == 1200
    assert synthetic_tariff.price_at(time(4)) == 2000


def test_historical_tariff_covers_day_at_configured_boundaries():
    tariff = catalog.load_tariff()
    assert [(p.name, p.start, p.end, p.price_per_kwh) for p in tariff.periods] == [
        ("off_peak", time(0), time(6), 1620),
        ("normal", time(6), time(17, 30), 2700),
        ("peak", time(17, 30), time(22, 30), 4212),
        ("normal", time(22, 30), time(0), 2700),
    ]
    expected_prices = [1620] * (6 * 60) + [2700] * (11 * 60 + 30) + [4212] * (5 * 60) + [2700] * 90
    assert [tariff.price_at(time(hour, minute)) for hour in range(24) for minute in range(60)] == expected_prices


def test_tariff_with_gap_is_rejected():
    with pytest.raises(ValidationError, match="phủ 0 lần"):
        Tariff(source="test", periods=[TariffPeriod(name="day", start=time(6), end=time(22), price_per_kwh=1)])


def test_all_scenarios_load_with_unique_ids():
    scenarios = catalog.list_scenarios()
    ids = [s.scenario_id for s in scenarios]
    assert set(ids) == {"hybrid_evening", "hybrid_power_drop"}
    assert len(ids) == len(set(ids))


def test_scenario_connectors_exist_in_station():
    """Kịch bản trong danh mục phải trỏ tới cổng có trong station.yaml."""
    known = {c.connector_id for c in catalog.load_station_config().connectors}
    for scenario in catalog.list_scenarios():
        for incident in scenario.incidents:
            assert incident.connector_id in (None, *known), f"{scenario.scenario_id}: {incident.connector_id}"


@pytest.mark.parametrize("scenario_id", ["peak_evening", "connector_failure", "power_drop"])
def test_retired_scenarios_are_not_loadable_from_the_catalog(scenario_id):
    with pytest.raises(catalog.UnknownScenarioError):
        catalog.load_scenario(scenario_id)


def test_unknown_scenario_raises_specific_error():
    with pytest.raises(catalog.UnknownScenarioError):
        catalog.load_scenario("khong_co")


def test_catalog_only_accepts_bare_scenario_ids():
    with pytest.raises(catalog.UnknownScenarioError):
        catalog.load_scenario("nested/scenario")


def test_negotiation_config_keeps_auto_trigger_disabled():
    cfg = catalog.load_negotiation_config()
    assert cfg.auto_trigger_enabled is False
