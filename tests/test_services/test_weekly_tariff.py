"""G7.3 exact weekly boundaries and adapter projection; no optimizer changes."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from scripts.seed_catalog import load_tariff_manifest
from src.llm_chat.mock_llm import try_deterministic_tariff_decision
from src.models.station import WeeklyTariff
from src.services import catalog, simulation_service
from src.services.hybrid_planner import _sim_tariff
from src.services.tariff_query import tariff_info

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
SATURDAY = date(2026, 11, 28)
SUNDAY = SATURDAY + timedelta(days=1)


def test_all_10080_minutes_and_utc_equivalence():
    tariff = load_tariff_manifest()
    assert len(tariff.periods) == 26
    monday = SATURDAY - timedelta(days=5)
    for i in range(7 * 1440):
        at = datetime.combine(monday, time(), tzinfo=TZ) + timedelta(minutes=i)
        minute = i % 1440
        expected = 1620 if minute < 360 else 4212 if i // 1440 < 6 and 1050 <= minute < 1350 else 2700
        assert tariff.price_at(at) == tariff.price_at(at.astimezone(UTC)) == expected
    assert tariff.periods[-1].label.endswith("24:00")
    assert tariff.vat_included is False and tariff.verified is False
    with pytest.raises(ValueError, match="aware"):
        tariff.price_at(datetime(2026, 11, 29, 17, 30))
    with pytest.raises(ValueError, match="aware"):
        tariff.price_at(time(17, 30))


@pytest.mark.parametrize(
    "case", ["gap", "overlap", "missing_sunday", "nan", "bad_day", "bad_timezone", "backwards_date", "float_minute"]
)
def test_invalid_week_never_validates(case):
    fields = load_tariff_manifest().definition()
    rows = fields["periods"]
    if case == "gap":
        rows[0]["end_minute"] -= 1
    elif case == "overlap":
        rows[0]["end_minute"] += 1
    elif case == "missing_sunday":
        fields["periods"] = [p for p in rows if p["weekday"] != 7]
    elif case == "nan":
        rows[0]["price_per_kwh"] = "NaN"
    elif case == "bad_day":
        rows[0]["weekday"] = 0
    elif case == "bad_timezone":
        fields["timezone"] = "Invalid/Zone"
    elif case == "backwards_date":
        fields["effective_to"] = fields["effective_from"]
    else:
        rows[0]["start_minute"] = 0.5
    with pytest.raises(ValidationError):
        WeeklyTariff.model_validate(fields)


def test_projection_full_horizon_across_sunday_and_seconds():
    tariff = load_tariff_manifest().pin(SATURDAY)
    now = datetime(2026, 11, 28, 17, 29, 30, tzinfo=TZ).astimezone(UTC)
    projected = _sim_tariff(tariff, now, 123, horizon_minutes=72 * 60)
    assert projected.starts == tuple(sorted(set(projected.starts)))
    for offset in range(72 * 60 + 1):
        assert projected.price_at(123 + offset) == tariff.price_at(now + timedelta(minutes=offset))


def test_tool_and_mock_use_simulated_weekday_no_hardcoded_fallback(monkeypatch):
    tariff = load_tariff_manifest().pin(SUNDAY)
    with catalog.tariff_fixture(tariff):
        assert tariff_info("17:30")["queried_price_vnd_per_kwh"] == 2700
        assert tariff_info("17:30", "2026-11-30")["queried_price_vnd_per_kwh"] == 4212
        assert tariff_info("24:00")["time_error"]
        answer = try_deterministic_tariff_decision("Giá điện Chủ nhật 17:30 là bao nhiêu?").final_answer
        assert "2.700" in answer and "2026-11-29" in answer and "chưa VAT" in answer
        assert "4.212" in try_deterministic_tariff_decision("Giá điện thứ 2 lúc 17:30?").final_answer
        assert "1.200" not in try_deterministic_tariff_decision("Biểu giá điện").final_answer


def test_sunday_kpi_uses_grid_energy_not_output():
    tariff = load_tariff_manifest().pin(SUNDAY)
    config = catalog.load_station_config()
    rows = [
        (datetime(2026, 11, 29, 17, 30, tzinfo=TZ), 60 * config.power_conversion_efficiency, 100),
        (datetime(2026, 11, 30, 17, 30, tzinfo=TZ), 60 * config.power_conversion_efficiency, 100),
    ]
    result = simulation_service.compute_kpis([], rows, tariff, config, [], 0)
    assert result.energy_cost_vnd == 2700 + 4212
