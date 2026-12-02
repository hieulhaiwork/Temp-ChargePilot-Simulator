import type { components } from "@/lib/api/schema";

type ConnectorSpec = components["schemas"]["ConnectorSpec"];

const ac = ["01", "02", "03"].map((index): ConnectorSpec => ({
  connector_id: `AC-${index}-1`, cabinet_id: `AC-${index}`, bay_id: `AC-${index}`, zone: "AC", max_power_kw: 11,
}));

const dc = ["01", "02", "03"].flatMap((index) => ["A", "B"].map((bay, port): ConnectorSpec => ({
  connector_id: `DC-${index}-${port + 1}`, cabinet_id: `DC-${index}`, bay_id: `DC-${index}-${bay}`,
  zone: "DC", max_power_kw: 60,
})));

export const s9StationConfig = {
  station_id: "CP-S9-DEMO",
  timezone: "Asia/Ho_Chi_Minh",
  power_limit_kw: 260,
  grid_input_limit_kw: 260,
  connectors: [...ac, ...dc],
};

export function s9IdleConnectors(exclude: string[]) {
  return s9StationConfig.connectors.filter((spec) => !exclude.includes(spec.connector_id)).map((spec) => ({
    connector_id: spec.connector_id, max_power_kw: spec.max_power_kw, status: "idle", power_kw: 0, booking_id: null,
  }));
}
