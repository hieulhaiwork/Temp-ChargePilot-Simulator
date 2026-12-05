"""PR-C0 (QA-C0-02): while the ARDM F01 reservation policy is OFF, StationConfig serializes exactly as before PR-C0, so
config hashes, experiment fingerprints and stored snapshots stay identical to B-safe (G0); when ON both fields appear."""

from src.services import catalog
from src.services.experiment import canonical_sha256  # the hash behind station_config_sha256

# station_config_sha256 of the default profile on B-safe / integration before PR-C0 (15336d6), QA-verified.
PINNED_DEFAULT_PROFILE_SHA256_PREFIX = "797020da"


def test_off_config_serializes_without_the_f01_fields_and_keeps_its_hash():
    config = catalog.load_station_config()
    assert config.reservation_enabled is False and config.reservation_policy is None
    dumped = config.model_dump(mode="json")
    assert "reservation_enabled" not in dumped and "reservation_policy" not in dumped
    assert "reservation_enabled" not in config.model_dump_json()
    assert canonical_sha256(dumped).startswith(PINNED_DEFAULT_PROFILE_SHA256_PREFIX)
    assert type(config).model_validate(dumped) == config  # round-trip restores the defaults


def test_on_config_serializes_both_fields_and_round_trips():
    raw = catalog._read_yaml(catalog._product_path("stations", f"{catalog.station_profile_id()}.yaml"))
    config = catalog.build_station_config({**raw, "reservation_enabled": True})
    dumped = config.model_dump(mode="json")
    assert dumped["reservation_enabled"] is True and dumped["reservation_policy"]["policy_id"]
    assert catalog.build_station_config(dumped) == config
    assert canonical_sha256(dumped) != canonical_sha256(catalog.load_station_config().model_dump(mode="json"))
