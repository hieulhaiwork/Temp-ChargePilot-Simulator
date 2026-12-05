from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src.models.charging import BookingSource, ServiceClass
from src.services import catalog, repository, runtime, simulation_service
from src.services.battle_service import BattleRequest, run_battle
from src.services.demo_trace_service import DemoTraceCollector, TraceRevision
from src.services.experiment import canonical_sha256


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
            source_kind="battle",
        )
        result = simulation_service.run_scenario(scenario, policy, strict_incidents=True, trace_observer=trace)
        bundle = trace.bundle
        assert bundle is not None
        bundles.append(bundle)
        assert bundle["provenance"]["workingTreeDirty"] is True
        assert bundle["provenance"]["runId"] == result.run_id
        assert bundle["provenance"]["experimentFingerprint"] == result.experiment.fingerprint
        assert bundle["provenance"]["workloadHash"] == result.inputs.workload_sha256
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
            price = tariff.price_at(time)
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


def test_s9_battle_matches_incident_schedule_and_preserves_live(clean_db):
    rt = runtime.get_runtime()
    before = rt.simulator.state()
    bookings = repository.list_bookings()
    battle = run_battle(
        BattleRequest(scenario_id="hybrid_power_drop", left_policy_id="B0", right_policy_id="M3a"),
        TraceRevision("a" * 40, None),
    )

    assert rt.simulator.state() == before
    assert repository.list_bookings() == bookings
    left, right = battle["left"], battle["right"]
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
    assert len(left["frames"]) == len(right["frames"]) == 1_441
    assert right["frames"][420]["gridInputLimitKw"] == 150.0
    dc012_at_480 = next(bay for bay in right["frames"][480]["bays"] if bay["connectorId"] == "DC-01-2")
    assert dc012_at_480["status"] == "fault" and dc012_at_480["powerKw"] == 0
    assert right["frames"][540]["gridInputLimitKw"] == 248.21052631578948
    dc012_at_600 = next(bay for bay in right["frames"][600]["bays"] if bay["connectorId"] == "DC-01-2")
    assert dc012_at_600["status"] != "fault"
    assert right["keyEventMinutes"] == sorted(set(right["keyEventMinutes"]))
    assert {420, 480} <= set(right["keyEventMinutes"])


def test_logical_workload_hash_preserves_pre_g84_format():
    scenario = catalog.load_scenario("hybrid_evening")
    config = catalog.load_station_config()
    start = datetime.combine(simulation_service.SIM_DATE, scenario.start_time, tzinfo=ZoneInfo(config.timezone))
    bookings = simulation_service.generate_bookings(scenario, config, start)
    # Reconstruct the pre-G8.4 offline schema exactly for legacy/default inputs.
    legacy = [row.model_dump(mode="json") for row in sorted(bookings, key=lambda row: row.booking_id)]
    for payload in legacy:
        for field in ("source", "service_class", "declared_departure_at"):
            del payload[field]
    expected = canonical_sha256(legacy)
    assert simulation_service.logical_workload_sha256(bookings) == expected
    enriched = [
        b.model_copy(
            update={
                "source": BookingSource.KIOSK_WALK_IN,
                "service_class": ServiceClass.BEST_EFFORT,
                "declared_departure_at": b.request.deadline,
            }
        )
        for b in reversed(bookings)
    ]
    assert simulation_service.logical_workload_sha256(list(reversed(bookings))) == expected
    # A deliberately enriched workload must retain its distinct provenance.
    assert simulation_service.logical_workload_sha256(enriched) != expected
