import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from shutil import copytree
from zoneinfo import ZoneInfo

import pytest
import yaml

from src.config import Settings, get_settings
from src.models.control import Role
from src.models.simulation import ScenarioPurpose
from src.models.station import StationConfig
from src.optimizer import registry
from src.services import catalog, runtime, simulation_service
from src.services.experiment import canonical_sha256
from tests.factories import STATION_FIXTURE_DIR, load_4port_fixture

S9 = "hybrid_9port"
EXTRA = "additional_station"
STATION = "CP-01"


@pytest.fixture
def product_config(tmp_path, monkeypatch):
    root = copytree(catalog.CONFIG_DIR, tmp_path / "config")
    monkeypatch.setattr(catalog, "CONFIG_DIR", root)
    return root


def _write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True), encoding="utf-8")


def _raw_station() -> dict:
    return catalog.load_station_config(S9).model_dump(mode="json")


def _additional_station(root: Path, **changes) -> dict:
    raw = _raw_station()
    raw["station_id"] = "CP-ADDITIONAL"
    raw["timezone"] = "UTC"
    raw["connectors"] = [c for c in raw["connectors"] if c["cabinet_id"] != "DC-03"]
    raw["cabinets"] = [c for c in raw["cabinets"] if c["cabinet_id"] != "DC-03"]
    raw["physical_zone_cap_kw"]["DC"] = 240.0
    raw.update(changes)
    _write_yaml(root / "stations" / f"{EXTRA}.yaml", raw)
    return raw


def _copy_scenario(root: Path, directory: str, scenario_id: str, **changes) -> None:
    path = root / "scenarios" / S9 / directory / f"{scenario_id}.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw.update(station_profile=EXTRA)
    raw.update(changes)
    _write_yaml(root / "scenarios" / EXTRA / directory / path.name, raw)


def test_shipped_station_matches_g0_normalized_snapshots(monkeypatch):
    root = catalog.CONFIG_DIR.parent
    snapshot_file = root / "tests" / "fixtures" / "stations" / "g0-station-snapshots.json"
    snapshots = json.loads(snapshot_file.read_text(encoding="utf-8"))["stations"]
    expected_s9 = snapshots["s9"]["after"]["sha256"]
    expected_4port = snapshots["canonical"]["after"]["sha256"]
    monkeypatch.delenv("STATION_PROFILE", raising=False)
    default_profile = Settings(_env_file=None).station_profile
    assert Settings.model_fields["station_profile"].default == S9
    assert default_profile == S9
    profiles = catalog.list_station_profiles()
    assert S9 in profiles
    assert "hybrid_4port" not in profiles
    assert not (catalog.CONFIG_DIR / "station.yaml").exists()
    s9 = catalog.load_station_config(default_profile)
    assert s9.station_id == STATION and len(s9.connectors) == 9
    assert s9.planning is not None
    assert s9.planning.dc_charging_model == "vinfast_profiles_v0_1"
    assert s9.planning.policy_id is None
    assert s9.planning.version is None
    assert s9.planning.parameters == {}
    historical = StationConfig.model_validate(
        yaml.safe_load((STATION_FIXTURE_DIR / "g75_260kw.yaml").read_text(encoding="utf-8")),
        extra="forbid",
    )
    g0_projection = historical.model_copy(update={"planning": None})
    assert s9.grid_input_limit_kw == pytest.approx(248.21052631578948)
    assert s9.zone_budgets_kw == {"AC": 19.8, "DC": 216.0}
    assert s9.connectors == historical.connectors and s9.cabinets == historical.cabinets
    assert canonical_sha256(g0_projection.model_dump(mode="json")) == expected_s9
    assert canonical_sha256(s9.model_dump(mode="json")) != expected_s9
    assert canonical_sha256(load_4port_fixture().model_dump(mode="json")) == expected_4port
    with pytest.raises(catalog.UnknownStationProfileError, match="hybrid_4port"):
        catalog.load_station_config("hybrid_4port")


@pytest.mark.parametrize("profile", ["missing", "", "../hybrid_9port", "hybrid_9port.yaml", "subdir/station"])
def test_unknown_or_invalid_profile_has_no_fallback(profile):
    with pytest.raises(catalog.UnknownStationProfileError):
        catalog.load_station_config(profile)


def test_product_catalog_rejects_links_to_fixtures(product_config):
    (product_config / "stations" / "linked.yaml").symlink_to(STATION_FIXTURE_DIR / "hybrid_4port.yaml")
    with pytest.raises(ValueError, match="Đường dẫn cấu hình sản phẩm"):
        catalog.load_station_config("linked")
    (product_config / "scenarios" / S9 / "battle" / "linked.yaml").symlink_to(
        STATION_FIXTURE_DIR.parent / "scenarios" / "hybrid_evening.yaml"
    )
    with pytest.raises(ValueError, match="Đường dẫn cấu hình sản phẩm"):
        catalog.load_scenario("linked", S9)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("bad_cabinet", "không có trong cabinets"),
        ("bad_zone", "khác zone"),
        ("duplicate_cabinet", "cabinet_id bị trùng"),
        ("duplicate_connector", "connector_id bị trùng"),
        ("grid", "alias"),
        ("zone_cap", "phải > 0"),
        ("efficiency", "power_conversion_efficiency"),
        ("supply", "Nguồn độc lập"),
        ("layout", "không khớp cổng"),
        ("dc_model", "Unknown dc_charging_model"),
        ("policy", "không có trong registry"),
        ("version", "không khớp version"),
        ("parameters", r"Station profile 'invalid'.*policy 'M2b'.*bad_parameter"),
    ],
)
def test_invalid_station_configs(product_config, change, message):
    raw = _raw_station()
    if change == "bad_cabinet":
        raw["connectors"][0]["cabinet_id"] = "missing"
    elif change == "bad_zone":
        raw["connectors"][0]["zone"] = "DC"
    elif change == "duplicate_cabinet":
        raw["cabinets"].append(raw["cabinets"][0])
    elif change == "duplicate_connector":
        raw["connectors"].append(raw["connectors"][0])
    elif change == "grid":
        raw["grid_input_limit_kw"] = 106
    elif change == "zone_cap":
        raw["physical_zone_cap_kw"]["DC"] = -1
    elif change == "efficiency":
        raw["power_conversion_efficiency"] = 1.01
    elif change == "supply":
        raw.update(supply_mode="independent", independent_grid_input_limit_kw={"AC": 50})
    elif change == "layout":
        raw["layout"] = {"bays": [dict(bay_id="AC-01", connector_id="missing", zone="AC", x=0, y=0, width=1, height=1)]}
    elif change == "dc_model":
        raw["planning"] = {"dc_charging_model": "missing"}
    elif change == "policy":
        raw["planning"] = {"policy_id": "missing"}
    elif change == "version":
        raw["planning"] = {"policy_id": "M2b", "version": "missing"}
    elif change == "parameters":
        raw["planning"] = {"policy_id": "M2b", "parameters": {"optimizer_dc": {"bad_parameter": 1}}}
    _write_yaml(product_config / "stations" / "invalid.yaml", raw)
    with pytest.raises(ValueError, match=message):
        catalog.load_station_config("invalid")


def test_invalid_yaml_is_identified_by_profile(product_config):
    (product_config / "stations" / "invalid.yaml").write_text("cabinets: [\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Station profile 'invalid'"):
        catalog.load_station_config("invalid")


async def test_new_profile_discovers_and_starts_with_own_api_and_runtime(product_config, monkeypatch, clean_db, client):
    extra = _additional_station(product_config, default_charging_efficiency=0.8)
    discovered = catalog.list_station_profiles()
    assert {EXTRA, S9}.issubset(discovered)
    assert "hybrid_4port" not in discovered
    monkeypatch.setattr(get_settings(), "station_profile", EXTRA)
    monkeypatch.setattr(get_settings(), "live_strategy", "B0")
    primary = runtime.get_runtime()
    data = (await client.get("/api/v1/station/config")).json()
    assert data["station_id"] == primary.config.station_id == extra["station_id"]
    assert len(data["connectors"]) == len(primary.simulator.state().connectors) == 7
    assert primary.scheduler.policy_id == "B0"

    other = catalog.load_station_config(S9)
    scenario = catalog.load_scenario("hybrid_evening", S9)
    start = datetime.combine(simulation_service.SIM_DATE, scenario.start_time, ZoneInfo(other.timezone))
    simulated = runtime.build_sim_runtime(scenario, "M3b", other, catalog.load_tariff(), start)
    second = runtime.build_sim_runtime(scenario, "M3a", other, catalog.load_tariff(), start)
    assert runtime.fork_runtime(primary, []).config.default_charging_efficiency == 0.8
    assert runtime.fork_runtime(simulated, []).config.default_charging_efficiency == 0.98
    simulated.config.connectors.pop()
    simulated.config.zone_budgets_kw["AC"] = 1.0
    assert (
        len(second.config.connectors) == len(other.connectors) == len(catalog.load_station_config(S9).connectors) == 9
    )
    assert second.config.zone_budgets_kw["AC"] == 19.8
    assert len(primary.config.connectors) == 7
    monkeypatch.setattr(get_settings(), "station_profile", S9)
    assert runtime.primary_station_profile_id() == EXTRA
    assert runtime.primary_station_config().station_id == extra["station_id"]


def test_scenarios_discover_by_scope_and_reuse_ids(product_config):
    _additional_station(product_config)
    _copy_scenario(product_config, "battle", "hybrid_evening", n_vehicles=5)
    _copy_scenario(product_config, "interactive", "typical_day", n_vehicles=3)
    assert [s.scenario_id for s in catalog.list_scenarios(S9, "battle")] == ["hybrid_evening", "hybrid_power_drop"]
    assert [s.scenario_id for s in catalog.list_scenarios(S9, "interactive")] == ["typical_day"]
    assert [s.scenario_id for s in catalog.list_scenarios(EXTRA, "battle")] == ["hybrid_evening"]
    assert catalog.load_scenario("hybrid_evening", S9).n_vehicles == 16
    assert catalog.load_scenario("hybrid_evening", EXTRA).n_vehicles == 5
    assert catalog.load_scenario("typical_day", EXTRA, ScenarioPurpose.INTERACTIVE).n_vehicles == 3
    with pytest.raises(catalog.UnknownScenarioError):
        catalog.load_scenario("typical_day", EXTRA, "battle")
    with pytest.raises(ValueError, match="purpose"):
        catalog.load_scenario("hybrid_evening", EXTRA, "unknown-purpose")
    with pytest.raises(catalog.UnknownStationProfileError):
        catalog.list_scenarios("missing_station")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"station_profile": S9}, "station_profile"),
        ({"purpose": "interactive"}, "purpose"),
        ({"power_limit_kw": 270}, "giới hạn nguồn"),
        ({"power_limit_kw": 0}, "power_limit_kw"),
        ({"n_vehicles": 0}, "n_vehicles"),
        ({"session_source": "acn"}, "workload"),
        ({"connectors": []}, "connectors"),
        ({"incidents": [{"type": "connector_fault", "at_minute": 1, "connector_id": "DC-03-1"}]}, "DC-03-1"),
        ({"incidents": [{"type": "connector_fault", "at_minute": 1440, "connector_id": "DC-01-1"}]}, "thời lượng"),
        ({"incidents": [{"type": "power_limit_change", "at_minute": 1, "new_power_limit_kw": 300}]}, "giới hạn nguồn"),
    ],
)
def test_incompatible_scenario_fails_catalog_validation(product_config, changes, message):
    _additional_station(product_config)
    _copy_scenario(product_config, "battle", "hybrid_evening", **changes)
    with pytest.raises(ValueError, match=message):
        catalog.load_scenario("hybrid_evening", EXTRA)


async def test_primary_policy_registry_extensible_with_versions_and_precedence(
    product_config, monkeypatch, client, as_role
):
    policy = replace(registry.policy_spec("M2b"), id="test-new-policy", version="test-v2")
    before = {key: registry.policy_spec(key) for key in registry.FROZEN_POLICY_IDS}
    registry.register_policy(policy)
    try:
        settings = get_settings()
        monkeypatch.setattr(settings, "live_strategy", policy.id)
        assert runtime.live_policy(catalog.load_station_config(S9)) == (policy.id, {})
        assert runtime.get_runtime().scheduler.policy_version == "test-v2"
        as_role(Role.OPERATOR)
        data = (await client.get("/api/v1/simulation/policies")).json()
        assert [row["policy_id"] for row in data if row["primary"]] == [policy.id]
        config = catalog.load_station_config(S9)
        scenario = catalog.load_scenario("hybrid_evening", S9)
        start = datetime.combine(simulation_service.SIM_DATE, scenario.start_time, ZoneInfo(config.timezone))
        configured = _additional_station(product_config, planning={"policy_id": "M3b", "version": "1"})
        assert configured["planning"]["policy_id"] == runtime.live_policy(catalog.load_station_config(EXTRA))[0]
        assert runtime.live_policy(catalog.load_station_config(EXTRA), policy.id) == (policy.id, {})
        assert (
            runtime.build_sim_runtime(scenario, "B0", config, catalog.load_tariff(), start).scheduler.policy_id == "B0"
        )
        assert {key: registry.policy_spec(key) for key in before} == before
    finally:
        registry.unregister_policy(policy.id)


def test_planning_validation_is_pure_data_and_checks_parameter_values(product_config, monkeypatch):
    monkeypatch.setattr(runtime, "make_station", lambda *a, **k: pytest.fail("make_station không được chạy khi load"))
    _additional_station(
        product_config,
        planning={"policy_id": "M2b", "version": "1", "parameters": {"optimizer_dc": {"horizon_minutes": 30}}},
    )
    loaded = catalog.load_station_config(EXTRA)
    assert loaded.planning is not None and loaded.planning.parameters["optimizer_dc"]["horizon_minutes"] == 30

    invalid_raw = _raw_station()
    invalid_raw["station_id"] = "CP-ADDITIONAL-BAD"
    invalid_raw["timezone"] = "UTC"
    invalid_raw["planning"] = {
        "policy_id": "M2b",
        "version": "1",
        "parameters": {"optimizer_dc": {"horizon_minutes": -5}},
    }
    _write_yaml(product_config / "stations" / "extra_invalid.yaml", invalid_raw)
    with pytest.raises(ValueError, match=r"Station profile 'extra_invalid'.*policy 'M2b'.*horizon_minutes"):
        catalog.load_station_config("extra_invalid")


def test_explicit_simulation_context_isolates_provenance_and_rejects_mismatch(product_config, monkeypatch):
    _additional_station(product_config)
    monkeypatch.setattr(get_settings(), "station_profile", EXTRA)
    primary = runtime.get_runtime()
    assert primary.station_profile_id == EXTRA

    s9_scenario = catalog.load_scenario("hybrid_evening", S9, ScenarioPurpose.BATTLE).model_copy(
        update={"duration_hours": 2, "n_vehicles": 3}
    )
    result = simulation_service.run_scenario(
        s9_scenario,
        "B0",
        station_profile_id=S9,
        scenario_purpose=ScenarioPurpose.BATTLE,
    )
    assert result.inputs is not None
    assert result.inputs.station_id == STATION
    assert result.inputs.station_profile_id == S9
    assert result.inputs.scenario_purpose == ScenarioPurpose.BATTLE

    extra_cfg = catalog.load_station_config(EXTRA)
    with pytest.raises(ValueError, match="không khớp với station_profile_id"):
        simulation_service.run_scenario(s9_scenario, "B0", station_config=extra_cfg, station_profile_id=S9)

    bad_scenario = s9_scenario.model_copy(update={"power_limit_kw": extra_cfg.grid_input_limit_kw + 10})
    with pytest.raises(ValueError, match="giới hạn nguồn"):
        simulation_service.run_scenario(bad_scenario, "B0", station_profile_id=EXTRA)


@pytest.mark.parametrize(
    "output_kw",
    [
        {"AC": -5, "DC": 30},
        {"AC": 500, "DC": 30},
        {"AC": 20},
        {"AC": float("nan"), "DC": 30},
        {"AC": 20, "DC": float("inf")},
        {"AC": 20, "DC": 30, "UNKNOWN": 10},
        {"AC": "invalid", "DC": 30},
        {"AC": True, "DC": 30},
    ],
)
def test_invalid_coordinator_output_kw_rejected_at_load(product_config, output_kw):
    raw = _raw_station()
    raw["planning"] = {
        "policy_id": "M3a",
        "version": "1",
        "parameters": {"coordinator": {"output_kw": output_kw}},
    }
    _write_yaml(product_config / "stations" / "invalid_output_kw.yaml", raw)
    with pytest.raises(ValueError, match=r"Station profile 'invalid_output_kw'.*policy 'M3a'.*coordinator.*output_kw"):
        catalog.load_station_config("invalid_output_kw")


@pytest.mark.parametrize(
    "output_kw",
    [
        {"AC": 20, "DC": 180},
        # Valid physical zone shares whose sum (33 + 240 = 273 kW) exceeds shared site output (248.21 * 0.95 = 235.8 kW)
        # and must be allowed so FixedShareCoordinator can derate proportionally at runtime.
        {"AC": 33, "DC": 240},
    ],
)
def test_valid_coordinator_output_kw_accepted_at_load(product_config, output_kw):
    _additional_station(
        product_config,
        planning={"policy_id": "M3a", "version": "1", "parameters": {"coordinator": {"output_kw": output_kw}}},
    )
    loaded = catalog.load_station_config(EXTRA)
    assert loaded.planning is not None
    assert loaded.planning.parameters["coordinator"]["output_kw"] == output_kw


def test_custom_coordinator_receives_full_scenario_context(product_config, monkeypatch):
    original = registry.COORDINATORS["fixed_share"]
    seen_grid_kw: list[float] = []

    def configure(params, scenario):
        assert scenario.grid_kw > 0
        seen_grid_kw.append(scenario.grid_kw)
        return original.configure(params, scenario)

    custom_coord_name = "test_grid_aware_fixed_share"
    custom_policy = replace(
        registry.policy_spec("M3a"),
        id="test-custom-scenario-policy",
        version="test-v1",
        coordinator=custom_coord_name,
    )
    frozen_before = {key: registry.policy_spec(key) for key in registry.FROZEN_POLICY_IDS}
    monkeypatch.setitem(
        registry.COORDINATORS,
        custom_coord_name,
        replace(original, configure=configure),
    )
    registry.register_policy(custom_policy)
    try:
        _additional_station(
            product_config,
            planning={
                "policy_id": custom_policy.id,
                "version": custom_policy.version,
                "parameters": {"coordinator": {"output_kw": {"AC": 22.0, "DC": 180.0}}},
            },
        )
        loaded = catalog.load_station_config(EXTRA)
        assert loaded.planning is not None
        assert seen_grid_kw and seen_grid_kw[0] == loaded.grid_input_limit_kw

        scenario = catalog.load_scenario("hybrid_evening", S9, ScenarioPurpose.BATTLE).model_copy(
            update={"station_profile": EXTRA, "duration_hours": 1, "n_vehicles": 2}
        )
        start = datetime.combine(simulation_service.SIM_DATE, scenario.start_time, ZoneInfo(loaded.timezone))
        sim_rt = runtime.build_sim_runtime(scenario, custom_policy.id, loaded, catalog.load_tariff(), start)
        assert sim_rt.scheduler.policy_id == custom_policy.id
        assert sim_rt.scheduler.policy_version == custom_policy.version
        result = simulation_service.run_scenario(
            scenario,
            custom_policy.id,
            station_config=loaded,
            station_profile_id=EXTRA,
            scenario_purpose=ScenarioPurpose.BATTLE,
        )
        assert result.policy_id == custom_policy.id
        assert result.policy_version == custom_policy.version
        assert len(seen_grid_kw) >= 2
        assert {key: registry.policy_spec(key) for key in frozen_before} == frozen_before
    finally:
        registry.unregister_policy(custom_policy.id)
