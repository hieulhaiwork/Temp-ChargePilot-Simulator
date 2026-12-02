from datetime import datetime

import pytest

from src.services import catalog, simulation_service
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
