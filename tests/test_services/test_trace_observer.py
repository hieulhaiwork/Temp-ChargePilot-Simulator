from datetime import timedelta

from src.models.charging import StrategyName
from src.models.events import EventType
from src.models.simulation import IncidentType
from src.services import catalog, simulation_service


def test_observer_matches_runtime_at_each_boundary_and_cannot_change_run(monkeypatch):
    scenario = catalog.load_scenario("hybrid_power_drop")
    runtimes = []
    kpi_outcomes = []
    build_sim_runtime = simulation_service.build_sim_runtime
    compute_kpis = simulation_service.compute_kpis

    def build(*args, **kwargs):
        runtime = build_sim_runtime(*args, **kwargs)
        runtimes.append(runtime)
        return runtime

    def compute(outcomes, *args):
        kpi_outcomes.append(tuple(row.model_copy(deep=True) for row in outcomes))
        return compute_kpis(outcomes, *args)

    monkeypatch.setattr(simulation_service, "build_sim_runtime", build)
    monkeypatch.setattr(simulation_service, "compute_kpis", compute)

    class Observer:
        def __init__(self):
            self.times = []
            self.events = []
            self.result = None
            self.outcomes = None

        def on_frame(self, frame):
            simulator = runtimes[-1].simulator
            assert frame.minute == simulator.minute == len(self.times)
            assert frame.station == simulator.state()
            assert frame.station.timestamp == simulator.now
            for session in frame.station.sessions:
                assert session.booking_id in frame.bookings
                assert (
                    frame.soc_pct_by_booking[session.booking_id]
                    == round(simulator.adapter.soc(session.booking_id), 9) * 100
                )
            self.times.append(frame.station.timestamp)
            self.events.extend((frame.minute, event.model_copy(deep=True)) for event in frame.events)

            frame.station.connectors.clear()
            frame.station.sessions.clear()
            frame.soc_pct_by_booking.clear()
            for event in frame.events:
                event.booking_id = "observer-mutation"
                event.violation_booking_ids.append("observer-mutation")
            for booking in frame.bookings.values():
                booking.request.soc_target = 10
            frame.bookings.clear()

        def on_complete(self, result, outcomes):
            self.result = result.model_copy(deep=True)
            self.outcomes = tuple(row.model_copy(deep=True) for row in outcomes)
            result.kpis.energy_cost_vnd = 0
            for row in outcomes:
                row.feasible = False

    control = simulation_service.run_scenario(scenario, StrategyName.SIM_B0, strict_incidents=True)
    observer = Observer()
    observed = simulation_service.run_scenario(
        scenario, StrategyName.SIM_B0, strict_incidents=True, trace_observer=observer
    )

    assert observer.result == observed
    assert kpi_outcomes[0] == kpi_outcomes[1] == observer.outcomes
    assert control.kpis.model_dump(exclude={"replan_p95_seconds"}) == observed.kpis.model_dump(
        exclude={"replan_p95_seconds"}
    )
    assert control.incidents == observed.incidents
    assert control.violations == observed.violations
    assert len(observer.times) == 1_441
    assert observer.times == [observer.times[0] + timedelta(minutes=minute) for minute in range(1_441)]
    assert observer.times[-1] == runtimes[-1].simulator.now
    event_times = [event.occurred_at for _, event in observer.events]
    assert event_times == sorted(event_times)
    assert len({event.event_id for _, event in observer.events}) == len(observer.events)
    incident_events = {
        IncidentType.POWER_LIMIT_CHANGE: EventType.POWER_LIMIT_CHANGED,
        IncidentType.CONNECTOR_FAULT: EventType.CONNECTOR_FAULT,
        IncidentType.CONNECTOR_RESTORED: EventType.CONNECTOR_RESTORED,
    }
    assert [
        (minute, event.type, event.connector_id, event.new_power_limit_kw)
        for minute, event in observer.events
        if event.type in incident_events.values()
    ] == [
        (row.at_minute, incident_events[row.type], row.connector_id, row.new_power_limit_kw)
        for row in scenario.incidents
    ]
