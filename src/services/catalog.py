"""Load station, scenario and negotiation YAML, and expose the pinned business snapshots.

Product vehicle and tariff snapshots come from PostgreSQL. Tests and benchmarks
may inject explicit fixtures using the scoped providers below.
"""

import math
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from src.config import get_settings
from src.models.charging import VehicleSpec
from src.models.negotiation import NegotiationConfig
from src.models.reservation_policy import ReservationPolicy
from src.models.simulation import IncidentType, Scenario, ScenarioPurpose, SessionSource
from src.models.station import StationConfig, SupplyMode, TariffSnapshot, WeeklyTariff
from src.services.reservation_policy import load_reservation_policy_from
from src.services.vehicle_catalog import CatalogSnapshot

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
_CONFIG_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
_run_catalog: CatalogSnapshot | None = None
_fixture_catalog: ContextVar[CatalogSnapshot | None] = ContextVar("fixture_vehicle_catalog", default=None)
_run_tariff: WeeklyTariff | None = None
_fixture_tariff: ContextVar[TariffSnapshot | None] = ContextVar("fixture_tariff", default=None)


class UnknownVehicleError(KeyError):
    """Mã xe không có trong danh mục — Agent phải hỏi lại cư dân, không tự đoán."""


class UnknownScenarioError(KeyError):
    """Không tìm thấy kịch bản trong catalog của trạm và mục đích yêu cầu."""


class UnknownStationProfileError(KeyError):
    """Không tìm thấy profile trong catalog trạm sản phẩm."""


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path} phải là một mapping YAML")
    return data


def _product_path(*parts: str) -> Path:
    root = CONFIG_DIR.resolve()
    path = root.joinpath(*parts)
    if path.resolve() != path:
        raise ValueError(f"Đường dẫn cấu hình sản phẩm không hợp lệ: {path.relative_to(root)}")
    return path


def station_profile_id(profile_id: str | None = None) -> str:
    resolved = get_settings().station_profile if profile_id is None else profile_id
    if not _CONFIG_ID.fullmatch(resolved):
        raise UnknownStationProfileError(f"Station profile ID không hợp lệ: {resolved!r}")
    return resolved


def list_station_profiles() -> list[str]:
    """Danh sách ID theo tên file, kiểm tra mọi profile được phát hiện."""
    profiles = sorted(path.stem for path in _product_path("stations").glob("*.yaml"))
    for profile in profiles:
        load_station_config(profile)
    return profiles


def load_station_config(profile_id: str | None = None) -> StationConfig:
    """Resolve profile lúc khởi tạo và cấp một bản cấu hình riêng cho caller."""
    profile = station_profile_id(profile_id)
    path = _product_path("stations", f"{profile}.yaml")
    if not path.is_file():
        raise UnknownStationProfileError(f"Không có station profile {profile!r}")
    config = _load_station_profile(path).model_copy(deep=True)
    if config.planning is not None:
        _validate_station_planning(config, profile)
    return config


@lru_cache(maxsize=32)
def _load_station_profile(path: Path) -> StationConfig:
    try:
        config = build_station_config(_read_yaml(path))  # PR-C0: + ARDM F01 reservation policy block
        _validate_station_topology(config)
    except (ValueError, yaml.YAMLError, ZoneInfoNotFoundError) as exc:
        raise ValueError(f"Station profile {path.stem!r}: {exc}") from exc
    return config


def _validate_station_topology(config: StationConfig) -> None:
    ZoneInfo(config.timezone)
    if not config.station_id.strip() or not config.name.strip():
        raise ValueError("station_id và name phải có giá trị")

    zones = {connector.zone for connector in config.connectors}
    if config.supply_mode == SupplyMode.INDEPENDENT and set(config.independent_grid_input_limit_kw or {}) != zones:
        raise ValueError("Nguồn độc lập phải khai giới hạn cho đúng các vùng có cổng")
    limits = [config.grid_input_limit_kw, *(c.max_power_kw for c in config.connectors)]
    limits.extend(c.output_limit_kw for c in config.cabinets)
    for values in (config.zone_budgets_kw, config.physical_zone_cap_kw, config.independent_grid_input_limit_kw):
        limits.extend((values or {}).values())
    limits.extend(config.optimizer.model_dump().values())
    limits.append(config.guard.max_state_age_seconds)
    if not all(math.isfinite(value) for value in limits):
        raise ValueError("Giới hạn vật lý và tham số lập lịch phải hữu hạn")

    connectors = {connector.connector_id: connector for connector in config.connectors}
    connector_bays = [connector.bay_id for connector in connectors.values() if connector.bay_id is not None]
    if len(set(connector_bays)) != len(connector_bays):
        raise ValueError("bay_id của các cổng không được trùng")
    if config.layout is None:
        return
    bay_ids = {bay.bay_id for bay in config.layout.bays}
    attached = [bay.connector_id for bay in config.layout.bays if bay.connector_id is not None]
    if len(bay_ids) != len(config.layout.bays) or len(set(attached)) != len(attached):
        raise ValueError("layout chứa bay_id hoặc connector_id bị trùng")
    for bay in config.layout.bays:
        if bay.connector_id is None:
            continue
        connector = connectors.get(bay.connector_id)
        if connector is None or connector.zone != bay.zone or connector.bay_id not in (None, bay.bay_id):
            raise ValueError(f"layout: ô {bay.bay_id!r} không khớp cổng {bay.connector_id!r}")
    if not set(connector_bays).issubset({bay.bay_id for bay in config.layout.bays if bay.connector_id is not None}):
        raise ValueError("layout thiếu ô đỗ đã gán cho cổng")


def _validate_station_planning(config: StationConfig, profile_id: str) -> None:
    from src.services.hybrid_planner import validate_planning_config
    from src.services.runtime import live_policy

    try:
        policy_id, parameters = live_policy(config)
        validate_planning_config(
            policy_id,
            parameters,
            config.planning.dc_charging_model if config.planning is not None else None,
            profile_id=profile_id,
            version=config.planning.version if config.planning is not None else None,
            station_config=config,
        )
    except ValueError as exc:
        if f"Station profile {profile_id!r}" in str(exc):
            raise
        raise ValueError(f"Station profile {profile_id!r}: {exc}") from exc


def load_negotiation_config() -> NegotiationConfig:
    return _load_negotiation_profile(get_settings().negotiation_profile)


@lru_cache(maxsize=2)
def _load_negotiation_profile(profile: str) -> NegotiationConfig:
    filename = {"default": "negotiation.yaml", "demo": "negotiation.demo.yaml"}[profile]
    return NegotiationConfig.model_validate(_read_yaml(CONFIG_DIR / filename))


def attach_run_catalog(snapshot: CatalogSnapshot) -> None:
    """Only a committed checkpoint snapshot is attached by application composition."""
    global _run_catalog
    if snapshot.run_id is None or _run_catalog is not None:
        raise RuntimeError("Cannot attach an unclaimed or second vehicle catalog")
    _run_catalog = snapshot


def detach_run_catalog(snapshot: CatalogSnapshot) -> None:
    global _run_catalog
    if _run_catalog is snapshot:
        _run_catalog = None


@contextmanager
def vehicle_catalog_fixture(snapshot: CatalogSnapshot) -> Iterator[None]:
    """Explicit historical/test composition, isolated to the caller's context."""
    token = _fixture_catalog.set(snapshot)
    try:
        yield
    finally:
        _fixture_catalog.reset(token)


def active_vehicle_catalog() -> CatalogSnapshot | None:
    return _run_catalog or _fixture_catalog.get()


def current_vehicle_catalog() -> CatalogSnapshot:
    snapshot = active_vehicle_catalog()
    if snapshot is None:
        raise RuntimeError("Vehicle catalog unavailable: migrate, explicitly seed and claim the checkpoint")
    return snapshot


# PR-C0 (ARDM F01 77227af, D-03 / amendment 7): reservation policy contract, OFF by default.
RESERVATION_POLICY_FILE = "reservation_policy.yaml"


def build_station_config(raw: dict, *, policy_path: Path | None = None) -> StationConfig:
    """Dựng StationConfig với MỘT nguồn chính sách đặt chỗ: `config/reservation_policy.yaml` (DEC-POLVER).

    - `reservation_enabled` bật và station.yaml không khai khối ⇒ khối được nạp từ file chính sách.
    - station.yaml có khai khối ⇒ phải trùng hash nội dung với file, lệch ⇒ raise (không để hai bản cùng
      policy_id/version nhưng khác giá trị).
    - Không bật và không khai khối ⇒ khối không được gắn vào StationConfig; PR-C0: khi tắt, hai trường F01 không được
      serialize (GET /station/config không có hai khoá này — coi vắng mặt = tắt), để hash cấu hình giữ nguyên (G0).
      File chính sách vẫn được đọc và kiểm tra, nên file hỏng làm khởi động thất bại dù F01 tắt (fail loudly).
    """
    raw = dict(raw)
    # PR-C0 adapter: one policy file per product config dir (CONFIG_DIR resolved at call time, like station profiles).
    file_policy = load_reservation_policy_from(policy_path or _product_path(RESERVATION_POLICY_FILE))
    inline = raw.get("reservation_policy")
    if inline is not None:
        inline_policy = ReservationPolicy.model_validate(inline)
        if file_policy is None or inline_policy.content_hash() != file_policy.content_hash():
            raise ValueError(
                "station.yaml: khối reservation_policy khác config/reservation_policy.yaml — "
                "chỉ giữ một nguồn (bỏ khối khỏi station.yaml)"
            )
    elif raw.get("reservation_enabled") is True:
        if file_policy is None:
            raise ValueError("reservation_enabled=true nhưng không có config/reservation_policy.yaml")
        raw["reservation_policy"] = file_policy.model_dump(mode="python")
    return StationConfig.model_validate(raw, extra="forbid")  # Showcase: unknown keys fail the load


def load_vehicle_catalog() -> dict[str, VehicleSpec]:
    return current_vehicle_catalog().specs()


def get_vehicle(vehicle_model: str) -> VehicleSpec:
    """Tra một mẫu xe. Raise UnknownVehicleError nếu không có trong danh mục."""
    try:
        return current_vehicle_catalog().get(vehicle_model)
    except KeyError:
        raise UnknownVehicleError(vehicle_model) from None


def attach_run_tariff(snapshot: WeeklyTariff) -> None:
    global _run_tariff
    if snapshot.catalog_source != "postgresql-pinned" or snapshot.reference_date is None or _run_tariff is not None:
        raise RuntimeError("Cannot attach an unpinned or second tariff")
    _run_tariff = snapshot


def detach_run_tariff(snapshot: WeeklyTariff) -> None:
    global _run_tariff
    if _run_tariff is snapshot:
        _run_tariff = None


@contextmanager
def tariff_fixture(snapshot: TariffSnapshot) -> Iterator[None]:
    token = _fixture_tariff.set(snapshot)
    try:
        yield
    finally:
        _fixture_tariff.reset(token)


def load_tariff() -> TariffSnapshot:
    if _run_tariff is not None:
        return _run_tariff
    fixture = _fixture_tariff.get()
    if fixture is None:
        raise RuntimeError("Tariff unavailable: migrate, seed and pin the checkpoint")
    return fixture.model_copy(deep=True)


def load_scenario(
    scenario_id: str, profile_id: str | None = None, purpose: ScenarioPurpose | str = ScenarioPurpose.BATTLE
) -> Scenario:
    """Nạp theo (station profile, purpose, scenario ID)."""
    profile = station_profile_id(profile_id)
    config = load_station_config(profile)
    return _load_scenario(scenario_id, profile, ScenarioPurpose(purpose), config)


def _load_scenario(scenario_id: str, profile: str, purpose: ScenarioPurpose, config: StationConfig) -> Scenario:
    if not _CONFIG_ID.fullmatch(scenario_id):
        raise UnknownScenarioError(f"Scenario ID không hợp lệ: {scenario_id!r}")
    path = _product_path("scenarios", profile, purpose.value, f"{scenario_id}.yaml")
    if not path.is_file():
        raise UnknownScenarioError(f"Không có kịch bản {profile}/{purpose}/{scenario_id}")
    try:
        data = _read_yaml(path)
        if data.pop("station_profile", None) != profile or data.pop("purpose", None) != purpose:
            raise ValueError("station_profile hoặc purpose không khớp thư mục")
        scenario = Scenario.model_validate(data, extra="forbid")
        if scenario.scenario_id != scenario_id:
            raise ValueError(f"scenario_id={scenario.scenario_id!r} không khớp tên file")
        validate_scenario(scenario, config)
    except (ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"Kịch bản {profile}/{purpose}/{scenario_id}: {exc}") from exc
    return scenario


def list_scenarios(
    profile_id: str | None = None, purpose: ScenarioPurpose | str = ScenarioPurpose.BATTLE
) -> list[Scenario]:
    profile = station_profile_id(profile_id)
    config = load_station_config(profile)
    purpose = ScenarioPurpose(purpose)
    directory = _product_path("scenarios", profile, purpose.value)
    return [_load_scenario(path.stem, profile, purpose, config) for path in sorted(directory.glob("*.yaml"))]


def validate_scenario(scenario: Scenario, config: StationConfig) -> None:
    """Kiểm tra kịch bản sản phẩm và các override tường minh trước khi thực thi."""
    if not 0 < scenario.power_limit_kw <= config.grid_input_limit_kw:
        raise ValueError("power_limit_kw phải dương và không vượt giới hạn nguồn của trạm")
    if scenario.session_source != SessionSource.SYNTHETIC:
        raise ValueError(f"Nguồn workload chưa hỗ trợ: {scenario.session_source}")
    connectors = {connector.connector_id for connector in config.connectors}
    events = set()
    for incident in scenario.incidents:
        power = incident.type == IncidentType.POWER_LIMIT_CHANGE
        key = (incident.at_minute, incident.connector_id)
        if key in events:
            raise ValueError(f"Sự cố trùng mốc phút và mục tiêu: {key}")
        events.add(key)
        if power:
            if incident.connector_id is not None or not 0 < incident.new_power_limit_kw <= config.grid_input_limit_kw:
                raise ValueError("Sự cố nguồn có mục tiêu hoặc giới hạn nguồn không hợp lệ")
        elif incident.connector_id not in connectors or incident.new_power_limit_kw is not None:
            raise ValueError(f"Sự cố tham chiếu cổng không hợp lệ: {incident.connector_id!r}")
