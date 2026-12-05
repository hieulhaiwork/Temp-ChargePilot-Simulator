"""ARDM F01 — chính sách đặt chỗ (F01-AC-01..06). Test ID theo W1_TASK_ADJUSTMENTS."""

import copy
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from src.models.ardm_contracts import ClockDomain, PolicySnapshotRef
from src.models.reservation_policy import GraceRule, PolicySnapshot, PressureState, ReservationPolicy
from src.models.station import PlanningPolicyConfig, StationConfig
from src.services.catalog import build_station_config, load_station_config
from src.services.reservation_policy import (
    CONFIG_PATH,
    PolicyViolation,
    check_arrival_window,
    check_dwell_terms,
    freeze_snapshot,
    load_reservation_policy_from,
    reserved_interval,
)

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _raw() -> dict:
    with CONFIG_PATH.open(encoding="utf-8") as f:
        return copy.deepcopy(yaml.safe_load(f)["reservation_policy"])


def _policy(**over) -> ReservationPolicy:
    return ReservationPolicy.model_validate({**_raw(), **over})


def _station_raw() -> dict:
    # PR-C0 adapter: Showcase keeps one file per station profile (config/stations/<profile>.yaml) instead of the single
    # config/station.yaml of the F01 base; the default profile is the shipped station configuration.
    from src.config import get_settings

    with (REPO / "config" / "stations" / f"{get_settings().station_profile}.yaml").open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_ardm_hz1_t01_horizon_bounds():
    assert _policy(booking_horizon_minutes=720).booking_horizon_minutes == 720
    for bad in (721, 0, -1):
        with pytest.raises(ValidationError):
            _policy(booking_horizon_minutes=bad)
    with pytest.raises(ValidationError):
        _policy(booking_horizon_minutes=719.5)


def test_ardm_hz1_t01_no_defaults():
    for key in ("booking_horizon_minutes", "min_lead_minutes", "max_dwell_minutes", "arrival_grace"):
        raw = _raw()
        del raw[key]
        with pytest.raises(ValidationError):
            ReservationPolicy.model_validate(raw)


def test_shipped_config_values():
    p = load_reservation_policy_from(CONFIG_PATH)
    assert p is not None
    assert (p.booking_horizon_minutes, p.min_lead_minutes) == (720, 15)
    assert p.max_dwell_minutes == {"AC": 840, "DC": 180}
    assert p.arrival_grace.resolve_minutes() == 15


def test_missing_file_gives_none(tmp_path):
    assert load_reservation_policy_from(tmp_path / "absent.yaml") is None


def test_ardm_hz3_t01_independent_of_mpc_horizon():
    """Đổi horizon_hours / horizon_minutes của optimizer không đổi pre-check, và ngược lại."""
    arrivals = [NOW + timedelta(minutes=m) for m in (-1, 0, 14, 15, 360, 600, 720, 721, 1500)]

    def verdicts(policy: ReservationPolicy) -> list:
        return [check_arrival_window(policy, now=NOW, requested_arrival=a) for a in arrivals]

    policy = _policy()
    baseline = verdicts(policy)
    for hours in (1, 6, 24, 48):  # MPC horizon_hours
        for opt_minutes in (15, 60, 1440):  # horizon_minutes của optimizer (planning.parameters)
            station = _station_raw()
            station["horizon_hours"] = hours
            station["planning"] = {"parameters": {"optimizer_dc": {"horizon_minutes": opt_minutes}}}
            cfg = StationConfig.model_validate(station)
            assert cfg.horizon_hours == hours
            assert verdicts(policy) == baseline  # pre-check không đọc các giá trị trên
    # ngược lại: đổi booking horizon không đổi horizon_hours / horizon_minutes của station
    station_before = StationConfig.model_validate(_station_raw())
    shorter = _policy(booking_horizon_minutes=600)
    assert verdicts(shorter) != baseline
    station_after = StationConfig.model_validate(_station_raw())
    assert station_after.horizon_hours == station_before.horizon_hours
    assert station_after.planning == station_before.planning
    assert "horizon_hours" not in ReservationPolicy.model_fields
    assert "horizon_minutes" not in ReservationPolicy.model_fields


def test_ardm_hz4_t01_layers_separate():
    """Bảy tham số ở đúng tầng: policy / điều khoản booking / thuật toán — không dồn hết vào Policy+Snapshot."""
    policy_fields = set(ReservationPolicy.model_fields)
    snapshot_fields = set(PolicySnapshot.model_fields) - {"values"}
    assert {"booking_horizon_minutes", "min_lead_minutes", "max_dwell_minutes", "arrival_grace"} <= policy_fields
    # điều khoản booking (thuộc ledger / request)
    booking_terms = {"soc_deadline", "planned_departure", "physical_departure", "requested_arrival"}
    assert not booking_terms & policy_fields
    assert not booking_terms & snapshot_fields
    # tầng thuật toán (MPC)
    assert not {"horizon_hours", "horizon_minutes"} & (policy_fields | snapshot_fields)
    # snapshot chỉ mang thông tin đóng băng, không nhân đôi giá trị chính sách
    assert not ((policy_fields - {"policy_id", "version"}) & snapshot_fields)


def test_ardm_f01_v8_t01_extra_forbid_and_misplaced():
    with pytest.raises(ValidationError):
        _policy(unknown_key=1)
    station = _station_raw()
    station["booking_horizon_minutes"] = 720
    with pytest.raises(ValidationError):
        StationConfig.model_validate(station)
    with pytest.raises(ValidationError):
        PlanningPolicyConfig.model_validate({"booking_horizon_minutes": 720})
    station = _station_raw()
    station["reservation_policy"] = {**_raw(), "extra": 1}
    with pytest.raises(ValidationError):
        StationConfig.model_validate(station)


@pytest.mark.parametrize("block", ["guard", "optimizer", "planning"])
def test_ardm_f01_v8_t01_misplaced_key_in_any_block_fails(block):
    for key in ("booking_horizon_minutes", "min_lead_minutes"):
        station = _station_raw()
        station.setdefault(block, {})
        station[block] = {**station[block], key: 720}
        with pytest.raises(ValidationError):
            StationConfig.model_validate(station)


def test_ardm_f01_v8_t01_nested_reservation_keys_fail():
    """Khoá đặt chỗ ở mọi vị trí lồng nhau (planning, connectors[], cabinets[], layout, layout.bays[]) làm hỏng nạp."""

    def planning_flag(s):
        s["planning"] = {"reservation_enabled": True}

    def planning_block(s):
        s["planning"] = {"reservation_policy": {"booking_horizon_minutes": 1440}}

    def planning_horizon(s):
        s["planning"] = {"booking_horizon_minutes": 1440}

    def connector(s):
        s["connectors"][0]["booking_horizon_minutes"] = 1440

    def cabinet(s):
        s["cabinets"][0]["min_lead_minutes"] = 0

    def layout(s):
        s["layout"] = {"booking_horizon_minutes": 1440, "bays": []}

    def bay(s):
        s["layout"] = {
            "bays": [{"bay_id": "b1", "zone": "AC", "x": 0, "y": 0, "width": 1, "height": 1, "reservation_enabled": 1}]
        }

    def deep_parameters(s):
        s["planning"] = {"parameters": {"coordinator": {"x": [{"booking_horizon_minutes": 1}]}}}

    for mutate in (planning_flag, planning_block, planning_horizon, connector, cabinet, layout, bay, deep_parameters):
        station = _station_raw()
        mutate(station)
        with pytest.raises(ValidationError):
            StationConfig.model_validate(station)
        with pytest.raises(ValidationError):
            build_station_config(station)


def test_ardm_f01_v8_t01_legal_top_level_positions_still_load():
    station = _station_raw()
    station["reservation_enabled"] = True
    station["reservation_policy"] = _raw()
    assert StationConfig.model_validate(station).reservation_enabled is True


def test_ardm_f01_v8_t01_misspelled_top_level_flag_fails():
    for key in ("reservation_enable", "reservations_enabled", "reservation_polcy"):
        station = _station_raw()
        station[key] = True
        with pytest.raises(ValidationError):
            StationConfig.model_validate(station)


def test_ardm_f01_v8_t01_required_when_enabled():
    station = _station_raw()
    station["reservation_enabled"] = True
    with pytest.raises(ValidationError):
        StationConfig.model_validate(station)
    station["reservation_policy"] = _raw()
    assert StationConfig.model_validate(station).reservation_policy is not None
    assert StationConfig.model_validate(_station_raw()).reservation_policy is None


def test_ardm_f01_xc_t01_cross_constraints():
    with pytest.raises(ValidationError):
        _policy(min_lead_minutes=720)  # T-1: min_lead < horizon
    with pytest.raises(ValidationError):
        _policy(max_dwell_minutes={"AC": 840})
    arrival = NOW + timedelta(minutes=30)
    p = _policy()
    # T-2: a < T <= D
    # a < T
    assert (
        check_dwell_terms(p, zone="DC", arrival=arrival, soc_deadline=arrival, planned_departure=arrival)
        == PolicyViolation.POLICY_ORDER_VIOLATED
    )
    # T <= D: T sau D ⇒ vi phạm
    assert (
        check_dwell_terms(
            p,
            zone="DC",
            arrival=arrival,
            soc_deadline=arrival + timedelta(minutes=60),
            planned_departure=arrival + timedelta(minutes=30),
        )
        == PolicyViolation.POLICY_ORDER_VIOLATED
    )
    # T-4: biên bằng vẫn qua; dwell đo từ nominal_start_frozen
    ok = arrival + timedelta(minutes=180)
    assert check_dwell_terms(p, zone="DC", arrival=arrival, soc_deadline=ok, planned_departure=ok) is None
    over = ok + timedelta(minutes=1)
    assert (
        check_dwell_terms(p, zone="DC", arrival=arrival, soc_deadline=over, planned_departure=over)
        == PolicyViolation.POLICY_DWELL_EXCEEDED
    )
    early = arrival - timedelta(minutes=5)
    assert (
        check_dwell_terms(
            p, zone="DC", arrival=arrival, soc_deadline=ok, planned_departure=ok, nominal_start_frozen=early
        )
        == PolicyViolation.POLICY_DWELL_EXCEEDED
    )
    end_ac = arrival + timedelta(minutes=840)
    assert check_dwell_terms(p, zone="AC", arrival=arrival, soc_deadline=end_ac, planned_departure=end_ac) is None


def test_planned_departure_is_required_no_implicit_t_equals_d_alias():
    """B-10: không alias ngầm T=D; thiếu planned_departure là lỗi gọi hàm, không phải dwell tới T."""
    p = _policy()
    a = NOW + timedelta(minutes=30)
    with pytest.raises(TypeError):
        check_dwell_terms(p, zone="DC", arrival=a, soc_deadline=a + timedelta(minutes=60))  # type: ignore[call-arg]
    # T trong ngưỡng nhưng D khai báo vượt max_dwell ⇒ bị bắt (trước đây có thể lọt khi D bị bỏ qua)
    assert (
        check_dwell_terms(
            p,
            zone="DC",
            arrival=a,
            soc_deadline=a + timedelta(minutes=60),
            planned_departure=a + timedelta(minutes=600),
        )
        == PolicyViolation.POLICY_DWELL_EXCEEDED
    )


def test_t3_reserved_interval_uses_departure_grace():
    p = _policy()
    a = NOW + timedelta(minutes=30)
    d = a + timedelta(minutes=120)
    assert reserved_interval(p, zone="AC", arrival=a, planned_departure=d) == (a, d + timedelta(minutes=15))
    assert reserved_interval(p, zone="DC", arrival=a, planned_departure=d) == (a, d + timedelta(minutes=10))
    with pytest.raises(ValueError):
        reserved_interval(p, zone="AC", arrival=a, planned_departure=a)


def test_ardm_f01_xc_t01_roles_not_swapped():
    """T = soc_deadline (target) đến TRƯỚC D = planned_departure; dwell đo tới D, không tới T."""
    p = _policy()
    a = NOW + timedelta(minutes=30)
    t, d = a + timedelta(minutes=60), a + timedelta(minutes=120)
    assert check_dwell_terms(p, zone="DC", arrival=a, soc_deadline=t, planned_departure=d) is None
    # đảo vai (T sau D) phải bị bắt
    assert (
        check_dwell_terms(p, zone="DC", arrival=a, soc_deadline=d, planned_departure=t)
        == PolicyViolation.POLICY_ORDER_VIOLATED
    )
    # T trong ngưỡng nhưng D vượt max_dwell[DC]=180 ⇒ dwell tính theo D
    d_far = a + timedelta(minutes=181)
    assert (
        check_dwell_terms(p, zone="DC", arrival=a, soc_deadline=t, planned_departure=d_far)
        == PolicyViolation.POLICY_DWELL_EXCEEDED
    )


def test_content_hash_must_be_lowercase_sha256_hex():
    p = _policy()
    good = p.content_hash()
    PolicySnapshotRef(policy_id=p.policy_id, version=1, content_hash=good)
    for bad in ("x", good[:-1], good.upper(), good + "0", "g" * 64):
        with pytest.raises(ValidationError):
            PolicySnapshotRef(policy_id=p.policy_id, version=1, content_hash=bad)
        with pytest.raises(ValidationError):
            PolicySnapshot(policy_id=p.policy_id, version=p.version, frozen_at=NOW, content_hash=bad, values=p)
    # đúng dạng nhưng sai nội dung vẫn bị bắt bởi kiểm nhất quán
    with pytest.raises(ValidationError):
        PolicySnapshot(policy_id=p.policy_id, version=p.version, frozen_at=NOW, content_hash="0" * 64, values=p)


def test_max_active_per_resident_literal_1():
    with pytest.raises(ValidationError):
        _policy(max_active_per_resident=2)


def test_grace_rule_requires_insufficient_data():
    with pytest.raises(ValidationError):
        GraceRule(kind="BY_PRESSURE", by_state_minutes={PressureState.HIGH: 5})
    rule = GraceRule(kind="BY_PRESSURE", by_state_minutes={PressureState.INSUFFICIENT_DATA: 15, PressureState.HIGH: 5})
    assert rule.resolve_minutes(PressureState.HIGH) == 5
    assert rule.resolve_minutes(PressureState.LOW) == 15


def test_snapshot_freezes_grace_and_hash():
    p = _policy()
    snap = freeze_snapshot(p, frozen_at=NOW)
    assert snap.arrival_grace_minutes_frozen == 15
    assert snap.ref == PolicySnapshotRef(policy_id=p.policy_id, version=p.version, content_hash=p.content_hash())
    # đổi policy ⇒ snapshot cũ không đổi (HZ6)
    p2 = _policy(version=2, arrival_grace={"kind": "FIXED", "fixed_minutes": 5})
    assert p2.content_hash() != snap.content_hash
    assert snap.values.arrival_grace.resolve_minutes() == 15
    with pytest.raises(ValidationError):
        PolicySnapshot(policy_id=p.policy_id, version=p.version, frozen_at=NOW, content_hash="tampered", values=p)


def test_ardm_hz6_t01_old_snapshot_unchanged(tmp_path, monkeypatch):
    """confirm → đổi policy (file config + nạp lại) → booking cũ không đổi."""
    import src.services.reservation_policy as svc

    path = tmp_path / "reservation_policy.yaml"
    path.write_text(CONFIG_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(svc, "CONFIG_PATH", path)
    svc.load_reservation_policy.cache_clear()
    try:
        confirmed = svc.load_reservation_policy()
        snap = freeze_snapshot(confirmed, frozen_at=NOW)
        ref_before, dump_before = snap.ref, snap.model_dump(mode="json")

        # vận hành đổi file: version 2, horizon 600, dwell DC 120, grace 5
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw["reservation_policy"]
        block.update(version=2, booking_horizon_minutes=600)
        block["max_dwell_minutes"]["DC"] = 120
        block["arrival_grace"]["fixed_minutes"] = 5
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")
        svc.load_reservation_policy.cache_clear()
        changed = svc.load_reservation_policy()

        assert changed is not None and changed.version == 2 and changed.booking_horizon_minutes == 600
        assert snap.values.booking_horizon_minutes == 720
        assert snap.values.max_dwell_minutes["DC"] == 180
        assert snap.arrival_grace_minutes_frozen == 15
        assert snap.ref == ref_before and snap.model_dump(mode="json") == dump_before
        assert snap.content_hash == snap.values.content_hash() != changed.content_hash()
    finally:
        svc.load_reservation_policy.cache_clear()


def test_snapshot_is_deeply_immutable_and_isolated_from_source_policy():
    """Sửa lồng nhau (dict) bị chặn; snapshot không dùng chung đối tượng với policy nguồn / policy được cache."""
    source = _policy()
    snap = freeze_snapshot(source, frozen_at=NOW)
    h = snap.content_hash
    with pytest.raises(ValidationError):
        snap.version = 3
    for target in (snap.values.max_dwell_minutes, snap.values.departure_grace_minutes, source.max_dwell_minutes):
        with pytest.raises(TypeError):
            target["DC"] = 9999
        with pytest.raises(TypeError):
            target.update(DC=9999)
        with pytest.raises(TypeError):
            target.pop("DC")
        with pytest.raises(TypeError):
            target.clear()
    assert snap.values.max_dwell_minutes is not source.max_dwell_minutes
    assert snap.values.max_dwell_minutes == {"AC": 840, "DC": 180}
    assert snap.content_hash == h == snap.values.content_hash() == source.content_hash()
    # đối tượng sâu vẫn copy / pickle được và vẫn chỉ đọc
    clone = copy.deepcopy(snap)
    assert clone == snap
    with pytest.raises(TypeError):
        clone.values.max_dwell_minutes["AC"] = 1


def test_grace_rule_by_state_is_immutable():
    rule = GraceRule(kind="BY_PRESSURE", by_state_minutes={PressureState.INSUFFICIENT_DATA: 15, PressureState.HIGH: 5})
    with pytest.raises(TypeError):
        rule.by_state_minutes[PressureState.HIGH] = 0
    assert rule.resolve_minutes(PressureState.HIGH) == 5


def test_frozen_grace_must_be_producible_by_rule():
    p = _policy()
    ok = freeze_snapshot(p, frozen_at=NOW)
    assert ok.arrival_grace_minutes_frozen == 15
    with pytest.raises(ValidationError):
        PolicySnapshot(
            policy_id=p.policy_id,
            version=p.version,
            frozen_at=NOW,
            content_hash=p.content_hash(),
            values=p,
            arrival_grace_minutes_frozen=999,
        )
    by_pressure = _policy(
        arrival_grace={"kind": "BY_PRESSURE", "by_state_minutes": {"INSUFFICIENT_DATA": 15, "HIGH": 5}}
    )
    assert freeze_snapshot(by_pressure, frozen_at=NOW, pressure=PressureState.HIGH).arrival_grace_minutes_frozen == 5


def test_station_config_has_single_policy_source(tmp_path):
    """station.yaml không giữ bản thứ hai: bật cờ ⇒ nạp từ file chính sách; khối lệch file ⇒ lỗi."""
    file_policy = load_reservation_policy_from(CONFIG_PATH)
    assert file_policy is not None
    off = build_station_config(_station_raw())
    assert off.reservation_enabled is False and off.reservation_policy is None

    on_raw = {**_station_raw(), "reservation_enabled": True}
    on = build_station_config(on_raw)
    assert on.reservation_policy is not None
    assert on.reservation_policy.content_hash() == file_policy.content_hash()

    # khối khai trong station.yaml: trùng file ⇒ chấp nhận; lệch ⇒ lỗi
    same = build_station_config({**on_raw, "reservation_policy": _raw()})
    assert same.reservation_policy is not None
    with pytest.raises(ValueError):
        build_station_config({**on_raw, "reservation_policy": {**_raw(), "booking_horizon_minutes": 600}})

    # bật mà không có file ⇒ lỗi rõ ràng, không im lặng tắt
    with pytest.raises(ValueError):
        build_station_config(on_raw, policy_path=tmp_path / "absent.yaml")


def test_shipped_station_yaml_loads_through_catalog():
    cfg = load_station_config()
    assert cfg.reservation_enabled is False and cfg.reservation_policy is None


def test_arrival_window_boundaries():
    p = _policy()
    assert check_arrival_window(p, now=NOW, requested_arrival=NOW + timedelta(minutes=15)) is None
    assert check_arrival_window(p, now=NOW, requested_arrival=NOW + timedelta(minutes=720)) is None
    assert (
        check_arrival_window(p, now=NOW, requested_arrival=NOW + timedelta(minutes=14))
        == PolicyViolation.POLICY_LEAD_TOO_SHORT
    )
    assert (
        check_arrival_window(p, now=NOW, requested_arrival=NOW + timedelta(minutes=721))
        == PolicyViolation.POLICY_HORIZON_EXCEEDED
    )
    assert (
        check_arrival_window(p, now=NOW, requested_arrival=NOW - timedelta(minutes=1))
        == PolicyViolation.POLICY_ARRIVAL_IN_PAST
    )


_FORBIDDEN_HORIZON_VALUES = r"(?:24|48|1440|2880)"
_HORIZON_ASSIGN = re.compile(
    rf"booking_horizon\w*\s*[:=]\s*(?:Field\(\s*)?(?:default\s*=\s*)?{_FORBIDDEN_HORIZON_VALUES}\b", re.IGNORECASE
)
_HORIZON_DEFAULT = re.compile(r"booking_horizon\w*\s*:[^=\n]*=\s*(?!Field\()\S|booking_horizon[^\n]*default", re.I)
_HORIZON_TIMEDELTA = re.compile(
    rf"booking[_ ]horizon[^\n]*timedelta\((?:hours\s*=\s*(?:24|48)|minutes\s*=\s*{_FORBIDDEN_HORIZON_VALUES}\d?)\)",
    re.IGNORECASE,
)
_HORIZON_WORDS = re.compile(r"booking[_ ]horizon[^\n]*\b(?:24h|48h|24 giờ|48 giờ)", re.IGNORECASE)


def _scan_files() -> list[Path]:
    files = [p for root in ("src", "tests") for p in (REPO / root).rglob("*.py")]
    files += [p for p in (REPO / "config").rglob("*.yaml")]
    return [p for p in files if "node_modules" not in p.parts and p != Path(__file__).resolve()]


def test_ardm_hz7_t01_no_24h_48h_or_default_for_booking_horizon_anywhere():
    """Static: không có 24h/48h hay giá trị mặc định cho booking horizon ở src / config / tests."""
    offenders = []
    for path in _scan_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in (_HORIZON_ASSIGN, _HORIZON_DEFAULT, _HORIZON_TIMEDELTA, _HORIZON_WORDS):
            for m in pattern.finditer(text):
                offenders.append(f"{path.relative_to(REPO)}: {m.group(0)!r}")
    assert not offenders, offenders


def test_ardm_hz7_t01_scanner_catches_planted_defaults():
    """Oracle của chính bộ quét: các dạng vi phạm điển hình phải bị bắt."""
    planted = [
        "booking_horizon_minutes = 1440",
        "booking_horizon_minutes: int = 2880",
        "booking_horizon_minutes: 48",
        "booking_horizon = timedelta(hours=24)",
        "booking_horizon_minutes: int = Field(default=720)",
        "DEFAULT_BOOKING_HORIZON = 12  # booking horizon 24h",
    ]
    for line in planted:
        assert any(p.search(line) for p in (_HORIZON_ASSIGN, _HORIZON_DEFAULT, _HORIZON_TIMEDELTA, _HORIZON_WORDS)), (
            line
        )


def test_ardm_hz7_t01_every_policy_field_is_required():
    """Không giá trị mặc định ở mọi tầng chứa booking horizon."""
    assert all(f.is_required() for f in ReservationPolicy.model_fields.values())
    assert StationConfig.model_fields["reservation_policy"].default is None  # vắng = tắt, không phải 24h/48h
    assert "booking_horizon_minutes" not in StationConfig.model_fields
    assert "booking_horizon_minutes" not in PlanningPolicyConfig.model_fields


def test_clock_domain_has_no_replay():
    assert {c.value for c in ClockDomain} == {"LIVE", "SYNTHETIC"}
