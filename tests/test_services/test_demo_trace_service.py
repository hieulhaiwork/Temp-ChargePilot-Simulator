from datetime import datetime

import pytest

from src.models.charging import BookingStatus, ChargeMode, ChargeRequest
from src.models.simulation import IncidentType, ScheduledIncident
from src.services import catalog, repository, runtime, simulation_service
from src.services.demo_scenario import (
    DemoReplaySpec,
    DemoVehicleSpec,
    demo_station_config,
    run_demo_battle,
    trace_revision,
)
from src.services.demo_trace_service import DemoTraceCollector, TraceRevision


@pytest.mark.parametrize("scenario_id", ["hybrid_evening", "hybrid_power_drop"])
def test_collector_preserves_runner_cost_events_and_workload(scenario_id):
    config = catalog.load_station_config()
    tariff = catalog.load_tariff()
    scenario = catalog.load_scenario(scenario_id)
    # Dùng cấu hình trạm chuẩn làm fixture để kiểm tra collector ở cả hai policy.
    slots = {connector.connector_id: connector.bay_id for connector in config.connectors}

    bundles = []
    for policy in ("B0", "M3a"):
        trace = DemoTraceCollector(
            scenario,
            policy,
            config,
            tariff,
            slots,
            profile_id="test-configuration",
            revision=TraceRevision("a" * 40, "b" * 64),
            source_kind="replay",
        )
        result = simulation_service.run_scenario(scenario, policy, strict_incidents=True, trace_observer=trace)
        bundle = trace.bundle
        assert bundle is not None
        bundles.append(bundle)
        assert bundle["provenance"]["workingTreeDirty"] is True
        assert bundle["provenance"]["runId"] == result.run_id
        assert bundle["provenance"]["experimentFingerprint"] == result.experiment.fingerprint
        assert bundle["provenance"]["incidents"] == {
            "planned": len(scenario.incidents),
            "applied": len(scenario.incidents),
            "skipped": 0,
        }
        assert bundle["tariff"]["verified"] is tariff.verified
        assert len(bundle["frames"]) == 1_441
        assert bundle["frames"][-1]["minuteIndex"] == 1_440
        assert bundle["frames"][0]["cumulativeCostVnd"] == 0
        assert bundle["frames"][-1]["cumulativeCostVnd"] == result.kpis.energy_cost_vnd
        assert bundle["finalKpis"]["energyCostVnd"] == result.kpis.energy_cost_vnd
        assert bundle["finalKpis"]["onTimeRate"] == result.kpis.on_time_rate
        assert bundle["finalKpis"]["waitP90Minutes"] == result.kpis.wait_p90_minutes
        assert (
            bundle["finalKpis"]["appliedConstraintViolations"] == result.violations.applied_constraint_violation_count
        )

        cost = 0.0
        for frame in bundle["frames"][:-1]:
            time = datetime.fromisoformat(frame["stationNowIso"])
            price = tariff.price_at(time.time())
            assert frame["tariffPriceVndPerKwh"] == price
            assert frame["gridOutputKw"] == sum(bay["powerKw"] for bay in frame["bays"])
            assert frame["gridInputKw"] == frame["gridOutputKw"] / config.power_conversion_efficiency
            assert frame["cumulativeCostVnd"] == round(cost)
            cost += frame["gridInputKw"] / 60 * price
            vehicles = {vehicle["bookingId"]: vehicle for vehicle in frame["vehicles"]}
            assert set(frame["queueBookingIds"]) == {
                booking_id for booking_id, vehicle in vehicles.items() if vehicle["connectorId"] is None
            }
            for bay in frame["bays"]:
                booking_id = bay["occupiedBookingId"]
                if booking_id is not None:
                    assert vehicles[booking_id]["connectorId"] == bay["connectorId"]
                    assert vehicles[booking_id]["powerKw"] == bay["powerKw"]
        assert round(cost) == result.kpis.energy_cost_vnd

    left, right = (bundle["provenance"] for bundle in bundles)
    for key in ("scenarioHash", "workloadHash", "stationConfigHash", "tariffHash", "seed", "incidents"):
        assert left[key] == right[key]
    assert left["experimentFingerprint"] != right["experimentFingerprint"]


def test_s9_battle_isolates_canonical_config_and_enforces_power_drop_and_hero_continuity(clean_db):
    canonical = catalog.load_station_config()
    assert len(canonical.connectors) == 4
    assert canonical.grid_input_limit_kw == 106.0

    s9 = demo_station_config()
    assert len(s9.connectors) == 9
    assert s9.grid_input_limit_kw == 260.0
    assert s9.power_conversion_efficiency == 0.95

    rt = runtime.get_runtime()
    before_live_bookings = len(rt.store.active_bookings())
    before_db_bookings = len(repository.list_bookings())

    custom_hero = DemoVehicleSpec(
        display_name="Cư dân kiểm thử",
        vehicle_model="VF8_NEW_2026",
        zone="DC",
        soc_now=25,
        soc_target=80,
        arrival_minute=300,
        deadline_minute=540,
        source_booking_id="CP-REAL-999",
        consent_max_delay_minutes=30,
        allow_power_reduction=True,
        emergency_curtailment=True,
    )
    battle = run_demo_battle(
        DemoReplaySpec(
            scenario_id="hybrid_power_drop",
            seed=42,
            revision=2,
            urgent_minutes=(400,),
            hero_override=custom_hero,
        ),
        TraceRevision("a" * 40, None),
        source_kind="recomputed_replay",
    )

    assert len(rt.store.active_bookings()) == before_live_bookings
    assert len(repository.list_bookings()) == before_db_bookings
    assert catalog.load_station_config().grid_input_limit_kw == 106.0

    assert battle["scenarioId"] == "hybrid_power_drop"
    assert battle["revision"] == 2
    assert battle["hero"]["source_booking_id"] == "CP-REAL-999"

    left = battle["left"]
    right = battle["right"]
    assert left["provenance"]["policyId"] == "B0"
    assert right["provenance"]["policyId"] == "M3a"
    assert left["provenance"]["profileId"] == right["provenance"]["profileId"] == "S9"
    assert left["provenance"]["workloadHash"] == right["provenance"]["workloadHash"]
    assert (
        left["provenance"]["incidents"]
        == right["provenance"]["incidents"]
        == {
            "planned": 4,
            "applied": 4,
            "skipped": 0,
        }
    )
    assert "106" not in left["scenarioDescription"]
    assert len(left["frames"]) == len(right["frames"]) == 1_441

    # Kiểm tra các mốc power-drop & fault trong S9 power_drop
    assert right["frames"][420]["gridInputLimitKw"] == 150.0
    dc012_at_480 = next(bay for bay in right["frames"][480]["bays"] if bay["connectorId"] == "DC-01-2")
    assert dc012_at_480["status"] == "fault"
    assert dc012_at_480["powerKw"] == 0
    assert right["frames"][540]["gridInputLimitKw"] == 260.0
    dc012_at_600 = next(bay for bay in right["frames"][600]["bays"] if bay["connectorId"] == "DC-01-2")
    assert dc012_at_600["status"] != "fault"

    # Hero custom giữ sourceBookingId, và xe gấp mang ID demo-urgent-400 tách biệt hoàn toàn
    hero_rows = [v for v in right["frames"][305]["vehicles"] if v["bookingId"] == "demo-hero"]
    urgent_rows = [v for v in right["frames"][405]["vehicles"] if v["bookingId"] == "demo-urgent-400"]
    assert len(hero_rows) == 1 and hero_rows[0]["isHero"] is True
    assert hero_rows[0]["sourceBookingId"] == "CP-REAL-999"
    assert len(urgent_rows) == 1 and urgent_rows[0]["isHero"] is False
    assert urgent_rows[0]["sourceBookingId"] is None

    # Kiểm tra keyEvents hợp lệ và tăng đơn điệu
    assert right["keyEventMinutes"] == sorted(set(right["keyEventMinutes"]))
    assert 420 in right["keyEventMinutes"]
    assert 480 in right["keyEventMinutes"]
    assert 400 in right["keyEventMinutes"]

    # Đảm bảo tính nhất quán strict incidents trên custom incident hợp lệ
    custom_incident_battle = run_demo_battle(
        DemoReplaySpec(
            scenario_id="hybrid_evening",
            incidents=(
                ScheduledIncident(at_minute=450, type=IncidentType.POWER_LIMIT_CHANGE, new_power_limit_kw=180.0),
            ),
        ),
        trace_revision(),
        source_kind="recomputed_replay",
    )
    assert custom_incident_battle["right"]["provenance"]["incidents"] == {"planned": 1, "applied": 1, "skipped": 0}
    assert custom_incident_battle["right"]["frames"][450]["gridInputLimitKw"] == 180.0

    # Đảm bảo ChargeRequest/BookingStatus vẫn giữ hợp đồng chuẩn khi tạo xe mẫu
    req = ChargeRequest(
        vehicle_model="VF3",
        soc_now=20,
        soc_target=80,
        arrival_time=datetime.fromisoformat("2026-11-23T18:00:00+07:00"),
        deadline=datetime.fromisoformat("2026-11-23T21:00:00+07:00"),
        mode=ChargeMode.RESERVATION,
        zone="AC",
    )
    assert req.zone == "AC"
    assert BookingStatus.CONFIRMED.value == "confirmed"
