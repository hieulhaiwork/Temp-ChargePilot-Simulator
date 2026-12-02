import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { BackendStatusBanner } from "@/components/system/BackendStatusBanner";

const { usePathname, checkHealth } = vi.hoisted(() => ({
  usePathname: vi.fn<() => string>(),
  checkHealth: vi.fn(async () => ({ status: "ok" })),
}));

vi.mock("next/navigation", () => ({ usePathname }));
vi.mock("@/lib/api/queries", () => ({
  queries: { health: () => ({ queryKey: ["health"], queryFn: checkHealth }) },
}));

afterEach(cleanup);

it("starts the global backend health check only outside the independent demo route", async () => {
  const client = new QueryClient();
  const banner = <QueryClientProvider client={client}><BackendStatusBanner /></QueryClientProvider>;
  usePathname.mockReturnValue("/demo");
  const page = render(banner);
  expect(checkHealth).not.toHaveBeenCalled();

  usePathname.mockReturnValue("/operator");
  page.rerender(<QueryClientProvider client={client}><BackendStatusBanner /></QueryClientProvider>);
  await waitFor(() => expect(checkHealth).toHaveBeenCalledTimes(1));
});
