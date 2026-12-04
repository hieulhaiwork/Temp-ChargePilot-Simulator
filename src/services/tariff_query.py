"""Shared read-only tariff presentation, using the active simulated date."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from src.models.station import TariffSnapshot, WeeklyTariff
from src.services import catalog, runtime


def tariff_info(time_hhmm: str | None = None, date_iso: str | None = None) -> dict:
    tariff = catalog.load_tariff()
    result = {
        "verified": tariff.verified,
        "source_note": tariff.source,
        "currency": tariff.currency,
        "purpose": "grid_procurement",
        "vat_included": False,
        "price_note": "Giá điện đầu vào lưới, chưa VAT; không phải giá dịch vụ bán cho cư dân.",
        "periods": [format_period(p) for p in tariff.periods],
    }
    if isinstance(tariff, WeeklyTariff):
        result.update(version_id=tariff.version_id, version=tariff.version, timezone=tariff.timezone)
    if time_hhmm is None:
        return result
    try:
        parts = time_hhmm.strip().split(":")
        if len(parts) != 2 or not all(p.isdigit() for p in parts):
            raise ValueError
        at = time(*map(int, parts))
    except ValueError:
        result["time_error"] = "Giờ phải có định dạng HH:MM (24h)."
        return result
    if isinstance(tariff, WeeklyTariff):
        try:
            day = date.fromisoformat(date_iso) if date_iso else reference_day(tariff)
        except ValueError:
            result["time_error"] = "Ngày phải có định dạng YYYY-MM-DD."
            return result
        if day is None:
            result["time_error"] = "Cần ngày tra cứu."
            return result
        instant = datetime.combine(day, at, tzinfo=ZoneInfo(tariff.timezone))
        period = tariff.period_at(instant)
        result.update(queried_date=day.isoformat(), queried_weekday=day.isoweekday())
    else:
        period = tariff.period_at(at)
    formatted = format_period(period)
    result.update(
        queried_time=at.strftime("%H:%M"),
        queried_price_vnd_per_kwh=formatted["price_vnd_per_kwh"],
        queried_period=formatted["period"],
        queried_window=f"{formatted['start']}–{formatted['end']}",
    )
    return result


def reference_day(tariff: TariffSnapshot) -> date | None:
    if not isinstance(tariff, WeeklyTariff):
        return None
    now = runtime.primary_station_now()
    return now.astimezone(ZoneInfo(tariff.timezone)).date() if now is not None else tariff.reference_date


def format_period(period) -> dict:
    if hasattr(period, "weekday"):
        start, end = period.label.split("–")
        weekday = {"weekday": period.weekday}
    else:
        start, end = period.start.strftime("%H:%M"), period.end.strftime("%H:%M")
        weekday = {}
    return {
        "period": period.name,
        "start": start,
        "end": end,
        "price_vnd_per_kwh": float(period.price_per_kwh),
        **weekday,
    }
