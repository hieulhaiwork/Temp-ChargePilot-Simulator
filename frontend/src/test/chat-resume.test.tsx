import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChatPanel } from "@/components/resident/ChatPanel";
import { api } from "@/lib/api/client";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const quoteId = "b".repeat(32);

function showBookingCard(onOpenBook?: () => void) {
  const result = {
    response: "Xác nhận phương án VF8",
    session_id: "test-session-123",
    status: "needs_confirmation",
    pending: { tool: "confirm_booking", args: {}, quote_id: quoteId },
  };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
    new Response(`data: ${JSON.stringify({ type: "done", data: result })}\n\n`),
  ));
  render(<ChatPanel onOpenBook={onOpenBook} />, { wrapper });
  fireEvent.change(screen.getByLabelText("Tin nhắn cho Trợ lý sạc"), { target: { value: "Đặt lịch sạc" } });
  fireEvent.click(screen.getByRole("button", { name: "Gửi" }));
  return screen.findByRole("button", { name: /Xác nhận lịch/ });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("ChatPanel resume (S2 S3 G1 G4)", () => {
  it("resume trả 409 no_pending_confirmation → hiện thông báo và nút đặt bằng form", async () => {
    const patch = vi.spyOn(api, "PATCH").mockImplementation(async (path: string) => {
      if (path === "/api/v1/chat/sessions/{session_id}") {
        return {
          error: { detail: "Phiên chat không có yêu cầu nào đang chờ xác nhận", code: "no_pending_confirmation" },
          response: new Response(null, { status: 409 }),
        } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    const onOpenBook = vi.fn();
    const approveBtn = await showBookingCard(onOpenBook);
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(screen.getByText(/Chưa đặt được lịch qua Trợ lý/)).toBeTruthy();
    });
    const bookBtn = screen.getByRole("button", { name: /Đặt lịch bằng biểu mẫu/ });
    expect(bookBtn).toBeTruthy();
    fireEvent.click(bookBtn);
    expect(onOpenBook).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/Gửi lại yêu cầu sạc để lấy thẻ mới/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Xác nhận lịch/ })).toBeNull();
    expect(patch).toHaveBeenCalledExactlyOnceWith("/api/v1/chat/sessions/{session_id}", {
      params: { path: { session_id: "test-session-123" } },
      body: { resume: "approve", quote_id: quoteId },
    });
  });

  it("resume trả booking thành công → hiện trạng thái đã đặt lịch", async () => {
    vi.spyOn(api, "PATCH").mockImplementation(async (path: string) => {
      if (path === "/api/v1/chat/sessions/{session_id}") {
        return {
          data: {
            response: "Đã xác nhận đặt lịch sạc thành công.",
            session_id: "test-session-123",
            status: "answer",
            booking: {
              booking_id: "book-new-123",
              resident_id: "res-test",
              status: "confirmed",
              vehicle_model: "VF8_NEW_2026",
            },
          },
          response: new Response(),
        } as never;
      }
      return { error: { detail: "not found" }, response: new Response(null, { status: 404 }) } as never;
    });

    const approveBtn = await showBookingCard();
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(screen.getByText(/Đã chốt lịch thành công · Mã đặt lịch book-new-123/)).toBeTruthy();
    });
  });
});
