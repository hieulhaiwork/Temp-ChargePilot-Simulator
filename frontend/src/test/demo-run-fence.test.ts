import { afterAll, expect, it, vi } from "vitest";

import { API_URL } from "@/lib/env";
import { demoFetch, getDemoRunId, verifyDemoBackend } from "@/lib/interactive/connection";
import { createDemoRoleApiClient, getDemoRoleSession, setDemoRoleSession, resetAllDemoSessions } from "@/lib/interactive/sessionStore";
import { ReconnectingSocket, type SocketLike, type SocketStatus } from "@/lib/ws/client";

afterAll(() => { resetAllDemoSessions(); vi.unstubAllGlobals(); });

it("fences stale mutations and late responses, preserving credential but retiring generations", async () => {
  let run = "run-a";
  let resolveOld!: (response: Response) => void;
  let firstRead!: () => void;
  const readStarted = new Promise<void>((resolve) => { firstRead = resolve; });
  let delayed = true;
  let mutations = 0;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input instanceof Request ? input.url : String(input);
    if (url.endsWith("/demo/capability")) {
      return Response.json({ protocol: "chargepilot-demo-v1", live_profile: "hybrid_9port", run_id: run, run_status: "active" });
    }
    const headers = new Headers(init?.headers);
    const method = init?.method ?? (input instanceof Request ? input.method : "GET");
    if (method === "POST") mutations++;
    if (delayed && url.endsWith("/resident/profile")) {
      delayed = false;
      firstRead();
      return await new Promise<Response>((resolve) => { resolveOld = resolve; });
    }
    expect(headers.get("X-Expected-Run-ID")).toBe(run);
    return Response.json({}, { headers: { "X-Run-ID": run } });
  }));
  await verifyDemoBackend();
  expect(getDemoRunId()).toBe("run-a");
  const original = setDemoRoleSession({ token: "resident-jwt", role: "resident", userId: "a", displayName: "A" });
  const client = createDemoRoleApiClient("resident", demoFetch, original);
  const old = demoFetch(`${API_URL}/api/v1/resident/profile`).catch((error: unknown) => error);
  await readStarted;
  run = "run-b";
  await expect(demoFetch(`${API_URL}/api/v1/resident/bookings`, { method: "POST" })).rejects.toThrow(/run đã thay đổi/i);
  expect(mutations).toBe(0);
  expect(getDemoRoleSession("resident")?.token).toBe(original.token);
  expect(getDemoRoleSession("resident")?.generation).not.toBe(original.generation);
  resolveOld(Response.json({}, { headers: { "X-Run-ID": "run-a" } }));
  expect(await old).toBeInstanceOf(Error);
  await expect(client.GET("/api/v1/resident/profile")).rejects.toThrow(/run cũ/i);
  await expect(demoFetch(`${API_URL}/api/v1/resident/profile`)).resolves.toBeInstanceOf(Response);
  run = "run-a";
  await expect(verifyDemoBackend()).rejects.toThrow(/capability đã cũ/i);
  expect(getDemoRunId()).toBe("run-b");
});

it("does not deliver stale websocket frames or reconnect to a retired run", () => {
  let sent = "";
  const status: SocketStatus[] = [];
  const onMessage = vi.fn();
  const socket: SocketLike = {
    send(data) { sent = data; },
    close(code = 1000, reason = "") { this.onclose?.({ code, reason }); },
    onopen: null, onclose: null, onerror: null, onmessage: null,
  };
  const client = new ReconnectingSocket({
    url: "ws://127.0.0.1:8000/api/v1/ws/operator", expectedRunId: "run-b",
    getToken: () => "operator-jwt", onMessage, onStatus: (value) => status.push(value),
    createSocket: () => socket,
  });
  client.start();
  socket.onopen?.();
  expect(JSON.parse(sent)).toEqual({ type: "auth", token: "operator-jwt", expected_run_id: "run-b" });
  socket.onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: {}, run_id: "run-a", sent_at: "" }) });
  expect(onMessage).not.toHaveBeenCalled();
  expect(status.at(-1)).toBe("stale_run");
  socket.onmessage?.({ data: JSON.stringify({ type: "station_snapshot", payload: {}, run_id: "run-b", sent_at: "" }) });
  expect(onMessage).not.toHaveBeenCalled();
  client.stop();
});
