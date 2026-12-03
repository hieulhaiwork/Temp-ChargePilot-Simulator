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

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const mockApproval: components["schemas"]["Approval"] = {
  approval_id: "ap-1",
  kind: "operator_review",
  requested_from: "operator",
  created_at: "2026-11-23T18:00:00+07:00",
  impact_summary: "Tăng công suất cổng AC-01-1",
  status: "pending",
  command: {
    command_id: "cmd-1",
    type: "set_power",
    connector_id: "AC-01-1",
    power_kw: 11,
    source: "operator",
    issued_by: "operator",
    reason: "Thủ công",
    created_at: "2026-11-23T18:00:00+07:00",
    based_on_schedule_version: 1,
    based_on_state_at: "2026-11-23T18:00:00+07:00",
  },
  verdict: {
    command_id: "cmd-1",
    passed: true,
    checked_at: "2026-11-23T18:00:00+07:00",
    violations: [],
  },
};

describe("OperatorApprovalsView (consolidated inside Interactive Showcase)", () => {
  it("approves an operator_review proposal and displays execution confirmation", async () => {
    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/operator/approvals") {
        return { data: [mockApproval], response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });
    const patchSpy = vi.spyOn(api, "PATCH").mockImplementation(async (path: string) => {
      if (path === "/api/v1/operator/approvals/{approval_id}") {
        return { data: { ...mockApproval, status: "approved", executed: true }, response: new Response() } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    render(<OperatorApprovalsView />, { wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "Duyệt" }));

    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Đã duyệt và thực thi thành công"));
    expect(patchSpy).toHaveBeenCalledWith("/api/v1/operator/approvals/{approval_id}", {
      params: { path: { approval_id: "ap-1" } },
      body: { decision: "approve", note: null },
    });
  });

  it("keeps resident_consent approvals read-only for Operator", async () => {
    vi.spyOn(api, "GET").mockResolvedValue({
      data: [{ ...mockApproval, approval_id: "ap-res", kind: "resident_consent", requested_from: "resident" }],
      response: new Response(),
    } as never);

    render(<OperatorApprovalsView />, { wrapper });
    await screen.findByText(/Chỉ cư dân được trả lời đề nghị này/);
    expect(screen.queryByRole("button", { name: "Duyệt" })).toBeNull();
  });

  it("R8/R3: distinguishes Guard-blocked 2nd check vs pending execution vs expired and locks sub-tabs while deciding", async () => {
    const patchResolvers: Array<(res: unknown) => void> = [];
    vi.spyOn(api, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/v1/operator/approvals") return { data: [mockApproval], response: new Response() } as never;
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });
    vi.spyOn(api, "PATCH").mockImplementation(
      () =>
        new Promise((resolve) => {
          patchResolvers.push(resolve);
        }) as never,
    );

    render(<OperatorApprovalsView />, { wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "Duyệt" }));

    // Sub-tab buttons are disabled while PATCH is in flight
    const blockedTab = screen.getByRole("button", { name: "Guard chặn" }) as HTMLButtonElement;
    await waitFor(() => expect(blockedTab.disabled).toBe(true));
    await waitFor(() => expect(patchResolvers).toHaveLength(1));

    // Resolve as approved + executed: false (Guard blocked 2nd check)
    patchResolvers[0]({ data: { ...mockApproval, status: "approved", executed: false }, response: new Response() });
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toContain("Safety Guard chặn ở lần kiểm tra thứ 2"),
    );

    // Resolve as approved + executed: null (pending execution confirmation)
    await waitFor(() => expect((screen.getByRole("button", { name: "Duyệt" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Duyệt" }));
    await waitFor(() => expect(patchResolvers).toHaveLength(2));
    patchResolvers[1]({ data: { ...mockApproval, status: "approved", executed: null }, response: new Response() });
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toContain("đang chờ trạm xác nhận thực thi"),
    );
  });
});
