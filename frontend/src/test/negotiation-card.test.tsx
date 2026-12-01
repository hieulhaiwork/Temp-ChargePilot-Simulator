import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ChatAdvisory } from "@/components/copilot/ChatAdvisory";
import { NegotiationCard } from "@/components/resident/NegotiationCard";
import type { components } from "@/lib/api/schema";
import { resolveStructuredDeadline } from "@/lib/negotiationTime";

type Schema = components["schemas"];
type ResidentProposal = Schema["ResidentProposal"];

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  del: vi.fn(),
  keyCounter: 0,
}));

vi.mock("@/lib/api/client", () => ({
  api: { GET: mocks.get, POST: mocks.post, DELETE: mocks.del },
  unwrap: (call: Promise<unknown>) => call,
  newIdempotencyKey: () => `idem-key-${++mocks.keyCounter}`,
}));
vi.mock("@/lib/auth/session", () => ({
  useSession: () => ({ userId: "resident-1", role: "resident", token: "tok-1", generation: 1 }),
}));

function makeProposal(overrides: Partial<ResidentProposal> = {}): ResidentProposal {
  const futureExpiry = new Date(Date.now() + 10 * 60 * 1000).toISOString();
  return {
    proposal_id: "prop-001",
    booking_id: "B-101",
    status: "proposed",
    version: 1,
    applied: false,
    chosen_option_id: null,
    expires_at: futureExpiry,
    original: { target_soc_pct: 85, deadline: "2026-11-30T07:00:00+07:00" },
    current: { target_soc_pct: 85, deadline: "2026-11-30T07:00:00+07:00" },
    current_predicted_shortfall_kwh: 6.4,
    explanation: "Trạm đang cao tải nên lịch hiện tại dự kiến thiếu hụt 6,4 kWh.",
    options: [
      {
        option_id: "opt-ext-30",
        kind: "deadline",
        target_soc_pct: 85,
        deadline: "2026-11-30T07:30:00+07:00",
        deadline_extension_minutes: 30,
        target_reduction_pp: 0,
        predicted_soc_pct: 85,
        predicted_crossing_at: "2026-11-30T07:25:00+07:00",
        patch_sha256: "sha-ext-30",
      },
      {
        option_id: "opt-soc-75",
        kind: "soc",
        target_soc_pct: 75,
        deadline: "2026-11-30T07:00:00+07:00",
        deadline_extension_minutes: 0,
        target_reduction_pp: 10,
        predicted_soc_pct: 76,
        predicted_crossing_at: "2026-11-30T06:50:00+07:00",
        patch_sha256: "sha-soc-75",
      },
    ],
    ...overrides,
  };
}

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  mocks.get.mockReset();
  mocks.post.mockReset();
  mocks.del.mockReset();
  mocks.keyCounter = 0;
});

afterEach(cleanup);

it("renders original vs current commitment and approves selected option with Idempotency-Key and patch_sha256", async () => {
  const proposal = makeProposal();
  const appliedProposal = makeProposal({
    status: "applied",
    version: 2,
    applied: true,
    chosen_option_id: "opt-soc-75",
    current: { target_soc_pct: 75, deadline: "2026-11-30T07:00:00+07:00" },
  });
  mocks.post.mockResolvedValueOnce({
    proposal: appliedProposal,
    outcome: "applied",
    booking_id: "B-101",
    original_commitment: appliedProposal.original,
    effective_commitment: appliedProposal.current,
    current_booking_commitment: appliedProposal.current,
    applied: true,
    replayed: false,
    superseded_by_later_revision: false,
    detail: "Đã áp dụng phương án opt-soc-75.",
  });

  renderWithQuery(<NegotiationCard proposal={proposal} />);

  expect(screen.getByText("Cam kết gốc (bất biến)")).toBeTruthy();
  expect(screen.getByText("Cam kết hiệu lực hiện tại")).toBeTruthy();

  // Select the second option (75% at 07:00)
  const radios = screen.getAllByRole("radio");
  expect(radios).toHaveLength(2);
  fireEvent.click(radios[1]);

  // Explicit confirm button
  fireEvent.click(screen.getByRole("button", { name: /Xác nhận áp dụng phương án/i }));

  await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(1));
  expect(mocks.post).toHaveBeenCalledWith(
    "/api/v1/resident/negotiations/{proposal_id}/approve",
    expect.objectContaining({
      params: expect.objectContaining({
        path: { proposal_id: "prop-001" },
        header: { "Idempotency-Key": "idem-key-1" },
      }),
      body: {
        proposal_version: 1,
        option_id: "opt-soc-75",
        patch_sha256: "sha-soc-75",
        confirm: true,
        note: null,
      },
    }),
  );

  expect(await screen.findByText("Phương án đã được áp dụng")).toBeTruthy();
});

it("verifies NL counter-offer without auto-applying and uses bumped version on subsequent explicit approve", async () => {
  const proposal = makeProposal();
  const customOpt = {
    option_id: "opt-custom-78",
    kind: "soc" as const,
    target_soc_pct: 78,
    deadline: "2026-11-30T07:00:00+07:00",
    deadline_extension_minutes: 0,
    target_reduction_pp: 7,
    predicted_soc_pct: 78,
    predicted_crossing_at: "2026-11-30T06:55:00+07:00",
    patch_sha256: "sha-custom-78",
  };
  const updatedProposal = makeProposal({
    version: 2,
    options: [proposal.options[1], customOpt],
  });
  mocks.post
    .mockResolvedValueOnce({
      status: "option_verified",
      applied: false,
      proposal: updatedProposal,
      parsed: {
        intent: "counter_offer",
        allow_deadline_extension: false,
        latest_deadline: "2026-11-30T07:00:00+07:00",
        allow_target_soc_reduction: true,
        minimum_target_soc_pct: 78,
        desired_target_soc_pct: 78,
        referenced_option_id: null,
        requires_clarification: false,
        question: null,
      },
      recommended_option: customOpt,
      invalidated_option_ids: ["opt-ext-30"],
      candidate_rollouts: 1,
      clarification_question: null,
      rejection_reason: null,
      explanation: "Đã kiểm chứng phương án 78% trước 07:00.",
    })
    .mockResolvedValueOnce({
      proposal: { ...updatedProposal, status: "applied", version: 3, applied: true, chosen_option_id: "opt-custom-78" },
      outcome: "applied",
      booking_id: "B-101",
      original_commitment: updatedProposal.original,
      effective_commitment: { target_soc_pct: 78, deadline: "2026-11-30T07:00:00+07:00" },
      current_booking_commitment: { target_soc_pct: 78, deadline: "2026-11-30T07:00:00+07:00" },
      applied: true,
      replayed: false,
      superseded_by_later_revision: false,
      detail: "Đã áp dụng phương án opt-custom-78.",
    });

  renderWithQuery(<NegotiationCard proposal={proposal} />);

  fireEvent.change(screen.getByLabelText(/Đề xuất phương án khác/i), {
    target: { value: "07:00 không đổi, giảm còn 78% được" },
  });
  fireEvent.click(screen.getByRole("button", { name: /Kiểm chứng đề xuất/i }));

  expect(await screen.findByText("Phương án đề xuất đã được mô phỏng kiểm chứng")).toBeTruthy();
  // Crucially: only /counter-offer was called, NOT /approve!
  expect(mocks.post).toHaveBeenCalledTimes(1);
  expect(mocks.post.mock.calls[0][0]).toBe("/api/v1/resident/negotiations/{proposal_id}/counter-offer");

  // Resident explicitly clicks confirm -> approves the newly selected custom option with version 2!
  fireEvent.click(screen.getByRole("button", { name: /Xác nhận áp dụng phương án/i }));
  await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(2));
  expect(mocks.post.mock.calls[1][0]).toBe("/api/v1/resident/negotiations/{proposal_id}/approve");
  expect(mocks.post.mock.calls[1][1]).toMatchObject({
    body: {
      proposal_version: 2,
      option_id: "opt-custom-78",
      patch_sha256: "sha-custom-78",
      confirm: true,
    },
  });
});

it("opens structured fallback form on llm_fallback and submits structured counter-offer", async () => {
  const proposal = makeProposal();
  mocks.post
    .mockResolvedValueOnce({
      status: "llm_fallback",
      applied: false,
      proposal,
      parsed: {
        intent: "ambiguous",
        requires_clarification: true,
      },
      recommended_option: null,
      invalidated_option_ids: [],
      candidate_rollouts: 0,
      clarification_question: null,
      rejection_reason: null,
      explanation: "Trợ lý ngôn ngữ tạm gián đoạn.",
    })
    .mockResolvedValueOnce({
      status: "option_verified",
      applied: false,
      proposal: makeProposal({ version: 2 }),
      parsed: {
        intent: "counter_offer",
        allow_deadline_extension: false,
        allow_target_soc_reduction: true,
        minimum_target_soc_pct: 75,
        desired_target_soc_pct: 75,
        requires_clarification: false,
      },
      recommended_option: proposal.options[1],
      invalidated_option_ids: [],
      candidate_rollouts: 1,
      clarification_question: null,
      rejection_reason: null,
      explanation: "Đã kiểm chứng theo biểu mẫu.",
    });

  renderWithQuery(<NegotiationCard proposal={proposal} />);

  fireEvent.change(screen.getByLabelText(/Đề xuất phương án khác/i), {
    target: { value: "giảm còn 75%" },
  });
  fireEvent.click(screen.getByRole("button", { name: /Kiểm chứng đề xuất/i }));

  expect(await screen.findByText("Tạm thời chuyển sang biểu mẫu cấu trúc")).toBeTruthy();
  const socInput = screen.getByLabelText(/Mức pin tối thiểu/i);
  fireEvent.change(socInput, { target: { value: "75" } });
  fireEvent.click(screen.getByRole("button", { name: /Kiểm chứng theo biểu mẫu/i }));

  await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(2));
  expect(mocks.post.mock.calls[1][1]).toMatchObject({
    body: {
      proposal_version: 1,
      structured: expect.objectContaining({
        intent: "counter_offer",
        minimum_target_soc_pct: 75,
        allow_target_soc_reduction: true,
      }),
    },
  });
});

it("rejects proposal explicitly and renders inside ChatAdvisory for negotiation replies", async () => {
  const proposal = makeProposal();
  const rejectedProposal = makeProposal({ status: "rejected", version: 2 });
  mocks.post.mockResolvedValueOnce({
    proposal: rejectedProposal,
    outcome: "rejected",
    booking_id: "B-101",
    original_commitment: rejectedProposal.original,
    effective_commitment: rejectedProposal.current,
    current_booking_commitment: rejectedProposal.current,
    applied: false,
    replayed: false,
    superseded_by_later_revision: false,
    detail: "Đã giữ nguyên lịch sạc hiện tại.",
  });

  const advisory: NonNullable<Schema["ChatResponse"]["advisory"]> = [
    {
      kind: "negotiation",
      action: "inspect",
      status: "listed",
      summary: "Bạn đang có 1 đề xuất thương lượng.",
      applied: false,
      proposal,
      proposals: [proposal],
      counter_offer: null,
    },
  ];

  renderWithQuery(<ChatAdvisory advisory={advisory} sessionId="sess-1" />);

  expect(screen.getByText(/Lịch B-101/i)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Từ chối đề xuất/i }));

  await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(1));
  expect(mocks.post).toHaveBeenCalledWith(
    "/api/v1/resident/negotiations/{proposal_id}/reject",
    expect.objectContaining({
      params: expect.objectContaining({
        path: { proposal_id: "prop-001" },
        header: { "Idempotency-Key": "idem-key-1" },
      }),
      body: { proposal_version: 1, note: null },
    }),
  );
  expect(await screen.findByText("Bạn đã từ chối đề xuất")).toBeTruthy();
});


it("C02: clears preselected option after clarification or reject_requested counter-offer", async () => {
  const proposal = makeProposal();
  mocks.post.mockResolvedValueOnce({
    status: "clarification_needed",
    applied: false,
    proposal,
    parsed: {
      intent: "ambiguous",
      requires_clarification: true,
      question: "Bạn muốn chọn phương án nào khác?",
    },
    recommended_option: null,
    invalidated_option_ids: [],
    candidate_rollouts: 0,
    clarification_question: "Bạn muốn chọn phương án nào khác?",
    rejection_reason: null,
    explanation: "Bạn muốn chọn phương án nào khác?",
  });

  renderWithQuery(<NegotiationCard proposal={proposal} />);

  fireEvent.change(screen.getByLabelText(/Đề xuất phương án khác/i), {
    target: { value: "không đồng ý phương án 1" },
  });
  fireEvent.click(screen.getByRole("button", { name: /Kiểm chứng đề xuất/i }));

  expect(await screen.findByText("Cần làm rõ thêm thông tin")).toBeTruthy();
  const radios = screen.getAllByRole("radio") as HTMLInputElement[];
  expect(radios.every((radio) => !radio.checked)).toBe(true);
  const approveBtn = screen.getByRole("button", { name: /Xác nhận áp dụng phương án/i }) as HTMLButtonElement;
  expect(approveBtn.disabled).toBe(true);
});

it("C03: structured form handles equality without +24h, rejects earlier clock and invalid calendar ISO, and supports cross-midnight", async () => {
  const proposal = makeProposal({
    original: { target_soc_pct: 85, deadline: "2026-12-01T07:00:00+07:00" },
    current: { target_soc_pct: 85, deadline: "2026-12-01T07:00:00+07:00" },
  });
  mocks.post.mockResolvedValue({
    status: "option_verified",
    applied: false,
    proposal: makeProposal({ version: 2 }),
    parsed: {
      intent: "counter_offer",
      allow_deadline_extension: false,
      allow_target_soc_reduction: true,
      minimum_target_soc_pct: 75,
      desired_target_soc_pct: 75,
      latest_deadline: "2026-12-01T07:00:00+07:00",
      requires_clarification: false,
    },
    recommended_option: proposal.options[1],
    invalidated_option_ids: [],
    candidate_rollouts: 1,
    clarification_question: null,
    rejection_reason: null,
    explanation: "OK",
  });

  renderWithQuery(<NegotiationCard proposal={proposal} />);
  fireEvent.click(screen.getByRole("button", { name: /Nhập biểu mẫu cấu trúc/i }));

  const socInput = screen.getByLabelText(/Mức pin tối thiểu/i);
  const dlInput = screen.getByLabelText(/Hạn lấy xe muộn nhất/i);
  const submitBtn = screen.getByRole("button", { name: /Kiểm chứng theo biểu mẫu/i });

  // 1. Invalid calendar ISO -> blocked client-side (never overflows to March 2 or calls server).
  fireEvent.change(dlInput, { target: { value: "2026-02-30T07:30:00+07:00" } });
  fireEvent.click(submitBtn);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(mocks.post).not.toHaveBeenCalled();

  // 2. Earlier ambiguous clock (06:55 vs 07:00) -> blocked client-side (never blindly rolls +24h).
  fireEvent.change(dlInput, { target: { value: "06:55" } });
  fireEvent.click(submitBtn);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(mocks.post).not.toHaveBeenCalled();

  // 3. Equal clock (07:00 vs 07:00) + reduced SOC 75% -> same day 2026-12-01T07:00:00+07:00 AND allow_deadline_extension=false!
  fireEvent.change(socInput, { target: { value: "75" } });
  fireEvent.change(dlInput, { target: { value: "07:00" } });
  fireEvent.click(submitBtn);
  await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(1));
  expect(mocks.post.mock.calls[0][1]).toMatchObject({
    body: {
      structured: expect.objectContaining({
        latest_deadline: "2026-12-01T07:00:00+07:00",
        allow_deadline_extension: false,
        allow_target_soc_reduction: true,
        minimum_target_soc_pct: 75,
      }),
    },
  });
});

it("C03: genuine cross-midnight 23:55 -> 00:10 rolls to next day in structured form", async () => {
  const proposal = makeProposal({
    original: { target_soc_pct: 85, deadline: "2026-11-30T23:55:00+07:00" },
    current: { target_soc_pct: 85, deadline: "2026-11-30T23:55:00+07:00" },
  });
  mocks.post.mockResolvedValueOnce({
    status: "option_verified",
    applied: false,
    proposal: makeProposal({ version: 2 }),
    parsed: {
      intent: "counter_offer",
      allow_deadline_extension: true,
      allow_target_soc_reduction: false,
      latest_deadline: "2026-12-01T00:10:00+07:00",
      requires_clarification: false,
    },
    recommended_option: proposal.options[0],
    invalidated_option_ids: [],
    candidate_rollouts: 1,
    clarification_question: null,
    rejection_reason: null,
    explanation: "OK",
  });

  renderWithQuery(<NegotiationCard proposal={proposal} />);
  fireEvent.click(screen.getByRole("button", { name: /Nhập biểu mẫu cấu trúc/i }));
  fireEvent.change(screen.getByLabelText(/Hạn lấy xe muộn nhất/i), { target: { value: "00:10" } });
  fireEvent.click(screen.getByRole("button", { name: /Kiểm chứng theo biểu mẫu/i }));

  await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(1));
  expect(mocks.post.mock.calls[0][1]).toMatchObject({
    body: {
      structured: expect.objectContaining({
        latest_deadline: "2026-12-01T00:10:00+07:00",
        allow_deadline_extension: true,
      }),
    },
  });
});

it("C03: respects server simulation clock when browser wall clock is days ahead", () => {
  // Simulation time is 2026-11-23 12:00+07, expires at 12:15+07, while browser Date.now() is days later.
  const simProposal = {
    ...makeProposal({
      expires_at: "2026-11-23T12:15:00+07:00",
      status: "proposed",
    }),
    server_now: "2026-11-23T12:00:00+07:00",
  } as ResidentProposal;

  renderWithQuery(<NegotiationCard proposal={simProposal} />);

  // Must remain actionable (NOT falsely marked expired by browser wall clock!)
  expect(screen.queryByText("Đề xuất đã hết hạn")).toBeNull();
  expect(screen.getByText(/Hết hạn sau 15:00/i)).toBeTruthy();
  const approveBtn = screen.getByRole("button", { name: /Xác nhận áp dụng phương án/i }) as HTMLButtonElement;
  expect(approveBtn.disabled).toBe(false);
});


it("C03: resolveStructuredDeadline matches backend rules for equality, earlier clock, cross-midnight, sub-minute floor, and leap/invalid calendar", () => {
  // Equality stays same day (never +24h)
  expect(resolveStructuredDeadline("07:00", "2026-12-01T07:00:00+07:00")).toEqual({
    ok: true,
    iso: "2026-12-01T07:00:00+07:00",
    relation: "equal",
  });
  // Earlier ambiguous clock rejected (never blindly rolled +24h)
  expect(resolveStructuredDeadline("06:55", "2026-12-01T07:00:00+07:00").ok).toBe(false);
  // Genuine cross-midnight 23:55 -> 00:10 rolls +1 day
  expect(resolveStructuredDeadline("00:10", "2026-11-30T23:55:00+07:00")).toEqual({
    ok: true,
    iso: "2026-12-01T00:10:00+07:00",
    relation: "later",
  });
  // Invalid calendar dates rejected (no JS Date overflow)
  expect(resolveStructuredDeadline("2026-02-30T07:30:00+07:00", "2026-02-28T07:00:00+07:00").ok).toBe(false);
  expect(resolveStructuredDeadline("2026-02-29T07:30:00+07:00", "2026-02-28T07:00:00+07:00").ok).toBe(false);
  // Sub-minute ISO floored downward
  expect(resolveStructuredDeadline("2026-12-01T07:35:45+07:00", "2026-12-01T07:00:00+07:00")).toEqual({
    ok: true,
    iso: "2026-12-01T07:35:00+07:00",
    relation: "later",
  });
});
