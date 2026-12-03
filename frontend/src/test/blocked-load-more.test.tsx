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

function makeEntry(seq: number, connector: string, passed = false): Entry {
  return {
    entry_id: `entry-${seq}`,
    seq,
    timestamp: "2026-11-23T18:10:00+07:00",
    executed: passed,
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
      passed,
      checked_at: "2026-11-23T18:10:00+07:00",
      violations: passed ? [] : [{ rule: "connector_power_limit", detail: "Vượt công suất tối đa đầu nối" }],
    },
  } as Entry;
}

function ok(data: unknown) {
  return { data, response: new Response() } as never;
}

describe("R6: OperatorApprovalsView cursor pagination for Guard-blocked & Decision Log", () => {
  it("uses refreshed first-page next_cursor on 'Tải thêm' (not stale cursor) and paginates Decision Log", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    function wrapper({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
    }

    let refreshed = false;
    const getSpy = vi
      .spyOn(api, "GET")
      .mockImplementation(async (path: string, init?: { params?: { query?: { before?: number } } }) => {
        if (path === "/api/v1/operator/approvals") return ok([]);
        if (path === "/api/v1/operator/commands/blocked") {
          const before = init?.params?.query?.before;
          if (before === 10) {
            return ok({ items: [makeEntry(9, "DC-01-1")], next_cursor: 8, has_more: true });
          }
          if (before === 12) {
            return ok({ items: [makeEntry(11, "AC-02-1")], next_cursor: 10, has_more: false });
          }
          if (refreshed) {
            return ok({ items: [makeEntry(13, "AC-01-1"), makeEntry(12, "AC-01-1")], next_cursor: 12, has_more: true });
          }
          return ok({ items: [makeEntry(10, "AC-01-1")], next_cursor: 10, has_more: true });
        }
        if (path === "/api/v1/operator/decision-log") {
          const before = init?.params?.query?.before;
          if (before === 20) {
            return ok({ items: [makeEntry(19, "DC-02-1", true)], next_cursor: null, has_more: false });
          }
          return ok({ items: [makeEntry(20, "DC-01-1", true)], next_cursor: 20, has_more: true });
        }
        return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
      });

    render(<OperatorApprovalsView />, { wrapper });

    // 1. Guard-blocked cursor pagination + cursor refresh invariant
    fireEvent.click(screen.getByRole("button", { name: "Guard chặn" }));
    await waitFor(() => expect(screen.getAllByText(/set_power AC-01-1/).length).toBeGreaterThan(0));

    fireEvent.click(screen.getByRole("button", { name: "Tải thêm" }));
    await waitFor(() => expect(screen.getAllByText(/set_power DC-01-1/).length).toBeGreaterThan(0));

    // First page refreshes with newer entries (next_cursor advances 10 -> 12)
    refreshed = true;
    await queryClient.invalidateQueries({ queryKey: ["operator", "blocked"] });
    await waitFor(() => expect(screen.getAllByText(/set_power AC-01-1/).length).toBe(2));

    fireEvent.click(screen.getByRole("button", { name: "Tải thêm" }));
    await waitFor(() => expect(screen.getAllByText(/set_power AC-02-1/).length).toBeGreaterThan(0));

    // Must query before: 12 (from refreshed first page), NOT stale before: 8
    expect(getSpy).toHaveBeenCalledWith("/api/v1/operator/commands/blocked", { params: { query: { before: 12 } } });
    expect(getSpy).not.toHaveBeenCalledWith("/api/v1/operator/commands/blocked", { params: { query: { before: 8 } } });
    expect(screen.queryByRole("button", { name: "Tải thêm" })).toBeNull();

    // 2. Decision Log cursor pagination
    fireEvent.click(screen.getByRole("button", { name: "Nhật ký" }));
    await waitFor(() => expect(screen.getByText(/set_power DC-01-1/)).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Tải thêm" }));
    await waitFor(() => expect(screen.getByText(/set_power DC-02-1/)).toBeTruthy());
    expect(getSpy).toHaveBeenCalledWith("/api/v1/operator/decision-log", { params: { query: { before: 20 } } });
    expect(screen.queryByRole("button", { name: "Tải thêm" })).toBeNull();
  });
});
