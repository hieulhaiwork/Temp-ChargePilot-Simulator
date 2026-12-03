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

it("skips the global backend health check on canonical / and /demo Interactive Showcase routes", async () => {
  const client = new QueryClient();
  const banner = <QueryClientProvider client={client}><BackendStatusBanner /></QueryClientProvider>;
  usePathname.mockReturnValue("/");
  const page = render(banner);
  expect(checkHealth).not.toHaveBeenCalled();

  usePathname.mockReturnValue("/demo");
  page.rerender(<QueryClientProvider client={client}><BackendStatusBanner /></QueryClientProvider>);
  expect(checkHealth).not.toHaveBeenCalled();

  usePathname.mockReturnValue("/other");
  page.rerender(<QueryClientProvider client={client}><BackendStatusBanner /></QueryClientProvider>);
  await waitFor(() => expect(checkHealth).toHaveBeenCalledTimes(1));
});
