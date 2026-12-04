import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AndroidTimePicker } from "@/components/resident/BookingControls";

describe("G7.3 server tariff badge", () => {
  it("uses Sunday quote, then Monday quote, with no invented fallback", () => {
    const props = { label: "Giờ lấy xe", value: { hour: 17, minute: 30, dayOffset: 0 as const }, minAllowedTotal: 0, onChange: vi.fn() };
    const { rerender } = render(<AndroidTimePicker {...props} />);
    expect(screen.getByText("Chưa có biểu giá")).toBeTruthy();
    const quote = { at: "2026-11-29T17:30:00+07:00", weekday: 7, period: "normal", window: "06:00–24:00", price_vnd_per_kwh: 2700, purpose: "grid_procurement", vat_included: false };
    rerender(<AndroidTimePicker {...props} tariffQuote={quote} />);
    expect(screen.getByText(/CN · Bình thường/)).toBeTruthy();
    expect(screen.getByText(/chưa VAT/)).toBeTruthy();
    rerender(<AndroidTimePicker {...props} tariffQuote={{ ...quote, at: "2026-11-30T17:30:00+07:00", weekday: 1, period: "peak", price_vnd_per_kwh: 4212 }} />);
    expect(screen.getByText(/T2 · Cao điểm/)).toBeTruthy();
    expect(screen.queryByText(/CN · Bình thường/)).toBeNull();
  });
});
