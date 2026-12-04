"""Validated vehicle revisions and detached, immutable run catalog."""

import hashlib
import json
from collections.abc import Iterable
from logging import getLogger
from types import MappingProxyType
from typing import Annotated
from uuid import NAMESPACE_URL, uuid5

from pydantic import ConfigDict, Field

from src.models.charging import VehiclePin, VehicleSpec
from src.models.simulation import CatalogProvenance
from src.simulator import resolve_versioned_curve

ALIASES = MappingProxyType(
    {"VF3": "VINFAST_VF3_P001", "VF8_NEW_2026": "VINFAST_VF8_P001", "VF9_123": "VINFAST_VF9_P001"}
)
MODEL_CODE_PATTERN = r"^[A-Z][A-Z0-9]*_[A-Z0-9]+_P[0-9]{3}$"
logger = getLogger(__name__)


def catalog_hash(value: object) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


class VehicleDefinition(VehicleSpec):
    """Provisioning input and the published identity reconstructed from PostgreSQL."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    vehicle_model: Annotated[str, Field(pattern=MODEL_CODE_PATTERN, max_length=64)]
    legacy_code: str | None = None
    legacy_label: str | None = None
    manufacturer: Annotated[str, Field(min_length=1, max_length=32)]
    commercial_model: Annotated[str, Field(min_length=1, max_length=64)]
    model_year: int | None = Field(default=None, ge=1886, le=9999)
    variant: str | None = Field(default=None, max_length=128)
    revision_no: int = Field(gt=0)

    def validate_revision(self) -> "VehicleDefinition":
        if self.vehicle_model.split("_", 1)[0] != self.manufacturer:
            raise ValueError("Vehicle manufacturer does not match canonical code")
        if self.visual_asset_key is None:
            raise ValueError("Published vehicle requires a visual asset key")
        if self.legacy_code is not None and ALIASES.get(self.legacy_code) != self.vehicle_model:
            raise ValueError("Unsupported legacy vehicle mapping")
        if self.max_dc_kw is None:
            if self.dc_curve is not None or self.curve_version is not None:
                raise ValueError("An AC-only profile cannot publish a DC curve")
        else:
            if self.dc_curve is None or self.curve_version is None:
                raise ValueError("A DC vehicle revision requires a versioned curve")
            resolve_versioned_curve(self.dc_curve, self.curve_version, self.usable_capacity_kwh, self.max_dc_kw)
        if not {"usable_capacity_kwh", "max_ac_power_kw"} <= self.provenance.keys():
            raise ValueError("Missing capacity or AC provenance")
        if self.max_dc_kw is not None and not {"max_dc_kw", "dc_curve"} <= self.provenance.keys():
            raise ValueError("Missing DC limit or curve provenance")
        model_id = uuid5(NAMESPACE_URL, f"chargepilot:vehicle:{self.vehicle_model}").hex
        revision_id = uuid5(NAMESPACE_URL, f"chargepilot:vehicle:{self.vehicle_model}:{self.revision_no}").hex
        content_hash = catalog_hash(
            self.model_dump(mode="json", exclude={"model_id", "model_revision_id", "content_hash"})
        )
        for actual, expected in (
            (self.model_id, model_id),
            (self.model_revision_id, revision_id),
            (self.content_hash, content_hash),
        ):
            if actual is not None and actual != expected:
                raise ValueError(f"Vehicle revision identity or hash mismatch for {self.vehicle_model}")
        return self.model_copy(
            update={"model_id": model_id, "model_revision_id": revision_id, "content_hash": content_hash}
        )

    def public_spec(self) -> VehicleSpec:
        return VehicleSpec.model_validate(self.model_dump(include=set(VehicleSpec.model_fields)))


class CatalogSnapshot:
    """Published facts are detached at composition and returned as defensive copies."""

    __slots__ = ("_specs", "_run_id", "_digest", "_station_efficiency")

    def __init__(
        self, specs: Iterable[VehicleSpec], *, run_id: str | None = None, station_efficiency: float | None = None
    ) -> None:
        entries = [item.model_copy(deep=True) for item in specs]
        keyed = {item.vehicle_model: item for item in entries}
        if not keyed or len(entries) != len(keyed):
            raise ValueError("Empty catalog or duplicate vehicle model")
        if run_id is not None:
            if not set(ALIASES.values()) <= keyed.keys() or any(
                not isinstance(item, VehicleDefinition) or not item.content_hash for item in entries
            ):
                raise ValueError("G7.2 requires a complete, validated published vehicle catalog")
            if station_efficiency is None or not 0 < station_efficiency <= 1:
                raise ValueError("A pinned catalog requires the resolved station efficiency")
        self._specs = MappingProxyType(dict(sorted(keyed.items())))
        self._run_id = run_id
        self._station_efficiency = station_efficiency
        self._digest = catalog_hash(self.manifest())

    @property
    def run_id(self) -> str | None:
        return self._run_id

    @property
    def digest(self) -> str:
        return self._digest

    @property
    def versioned(self) -> bool:
        return all(item.model_revision_id for item in self._specs.values())

    def manifest(self) -> list[dict]:
        return [
            {
                **item.model_dump(mode="json"),
                **(
                    {"effective_efficiency": item.charging_efficiency or self._station_efficiency}
                    if self._run_id is not None
                    else {}
                ),
            }
            for item in self._specs.values()
        ]

    def provenance(self, station_efficiency: float) -> CatalogProvenance:
        manifest = self.manifest()
        return CatalogProvenance(
            source="postgresql-pinned" if self.run_id else "canonical-seed" if self.versioned else "historical",
            manifest_sha256=self.digest,
            content_sha256=catalog_hash(
                [{key: value for key, value in item.items() if key != "effective_efficiency"} for item in manifest]
            ),
            revisions=[
                {
                    **{
                        key: item.get(key)
                        for key in (
                            "vehicle_model",
                            "model_id",
                            "model_revision_id",
                            "revision_no",
                            "content_hash",
                            "dc_curve",
                            "curve_version",
                            "visual_asset_key",
                            "usable_capacity_kwh",
                            "max_ac_power_kw",
                            "max_dc_kw",
                        )
                    },
                    "effective_efficiency": item.get("effective_efficiency")
                    or item.get("charging_efficiency")
                    or station_efficiency,
                }
                for item in manifest
            ],
        )

    def specs(self) -> dict[str, VehicleSpec]:
        return {
            code: item.public_spec() if isinstance(item, VehicleDefinition) else item.model_copy(deep=True)
            for code, item in self._specs.items()
        }

    def get(self, code: str) -> VehicleSpec:
        if code in self._specs:
            resolved = code
        elif self.versioned:
            resolved = ALIASES.get(code, code)
            if resolved != code:
                logger.info("Resolved legacy vehicle catalog code %s", code)
        else:
            resolved = next((old for old, new in ALIASES.items() if new == code), code)
        item = self._specs[resolved]
        return item.public_spec() if isinstance(item, VehicleDefinition) else item.model_copy(deep=True)

    def pin(self, code: str) -> VehiclePin | None:
        if self._run_id is None:
            return None
        vehicle = self.get(code)
        return VehiclePin(
            run_id=self._run_id,
            model_id=vehicle.model_id,
            model_revision_id=vehicle.model_revision_id,
            vehicle_model=vehicle.vehicle_model,
            display_name=vehicle.display_name,
            visual_asset_key=vehicle.visual_asset_key,
            usable_capacity_kwh=vehicle.usable_capacity_kwh,
            max_dc_kw=vehicle.max_dc_kw,
            curve_id=vehicle.dc_curve,
            curve_version=vehicle.curve_version,
            effective_efficiency=vehicle.charging_efficiency or self._station_efficiency,
            content_hash=vehicle.content_hash,
        )
