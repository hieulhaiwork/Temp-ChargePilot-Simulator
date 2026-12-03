import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { OperatorApprovalsView } from "@/components/operator/OperatorApprovalsView";
import { api } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

type Entry = components["schemas"]["DecisionLogEntry"];

function makeEntry(seq: number, connector: string): Entry {
  return {
    entry_id: `entry-${seq}`,
    seq,
    timestamp: "2026-11-23T18:10:00+07:00",
    executed: false,
    note: "",
    command: {
      command_id: `cmd-${seq}`,
      type: "set_power",
      connector_id: connector,
      power_kw: 22,
      source: "optimizer",
      issued_by: "optimizer",
      reason: "Chống dao động",
      created_at: "2026-11-23T18:10:00+07:00",
      based_on_schedule_version: 1,
      based_on_state_at: "2026-11-23T18:10:00+07:00",
    },
    verdict: {
      command_id: `cmd-${seq}`,
      passed: false,
      checked_at: "2026-11-23T18:10:00+07:00",
      violations: [{ rule: "connector_power_limit", detail: "Vượt công suất tối đa đầu nối" }],
    },
  } as Entry;
}

describe("OperatorApprovalsView Guard-blocked & decision log tabs", () => {
  it("loads Guard-blocked commands and decision log entries inside the Operator panel", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function wrapper({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
    }

    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/operator/approvals") return { data: [], response: new Response() } as never;
      if (path === "/api/v1/operator/commands/blocked") {
        return { data: { items: [makeEntry(10, "AC-01-1")], next_cursor: null, has_more: false }, response: new Response() } as never;
      }
      if (path === "/api/v1/operator/decision-log") {
        return { data: { items: [makeEntry(11, "DC-01-1")], next_cursor: null, has_more: false }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    render(<OperatorApprovalsView />, { wrapper });
    fireEvent.click(screen.getByRole("button", { name: "Guard chặn" }));
    await waitFor(() => expect(screen.getByText(/set_power AC-01-1/)).toBeTruthy());
    expect(screen.getByText(/connector_power_limit/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Nhật ký" }));
    await waitFor(() => expect(screen.getByText(/set_power DC-01-1/)).toBeTruthy());
  });
});
