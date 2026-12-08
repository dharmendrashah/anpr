import { describe, expect, it, vi } from "vitest";
import { ApiError, createApi } from "./client";

function reply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status });
}

function setup(response: Response) {
  const fetchFn = vi.fn(async () => response);
  return { api: createApi(() => "secret-token", fetchFn), fetchFn };
}

describe("api client", () => {
  it("sends the token and parses the answer", async () => {
    const { api, fetchFn } = setup(reply(200, { total: 0, items: [] }));
    expect(await api.images({ status: "proposed", limit: 5 })).toEqual({ total: 0, items: [] });
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/images?status=proposed&limit=5");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer secret-token");
  });

  it("leaves out query parameters that were not given", async () => {
    const { api, fetchFn } = setup(reply(200, { total: 0, items: [] }));
    await api.images();
    expect((fetchFn.mock.calls[0] as unknown as [string])[0]).toBe("/api/images");
  });

  it("sends a JSON body with a content type for writes", async () => {
    const { api, fetchFn } = setup(reply(200, {}));
    await api.review("a/b", { annotations: [], unusable: true });
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/images/a%2Fb/review");
    expect(init.method).toBe("PUT");
    expect(init.body).toBe(JSON.stringify({ annotations: [], unusable: true }));
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("raises the server's message with the status code", async () => {
    const { api } = setup(reply(409, { error: "job j1 is running" }));
    await expect(api.createJob({ kind: "ingest", params: {} })).rejects.toMatchObject({
      status: 409,
      message: "job j1 is running",
    });
  });

  it("falls back to the status when the error is not JSON", async () => {
    const api = createApi(() => "t", async () => new Response("<html>bad gateway</html>", { status: 502 }));
    const error = await api.stats().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toBe("HTTP 502");
  });

  it("filters models by task", async () => {
    const { api, fetchFn } = setup(reply(200, { items: [] }));
    await api.models("plate");
    expect((fetchFn.mock.calls[0] as unknown as [string])[0]).toBe("/api/models?task=plate");
  });

  it("asks for edge events with only the filters that were given", async () => {
    const { api, fetchFn } = setup(reply(200, { items: [], total: 0 }));
    await api.edgeEvents({ device: "gate-01", decision: "held", limit: 20 });
    expect((fetchFn.mock.calls[0] as unknown as [string])[0]).toBe("/api/edge/events?device=gate-01&decision=held&limit=20");
  });

  it("registers a device and manages it by its id", async () => {
    const { api, fetchFn } = setup(reply(200, {}));
    await api.createDevice({ id: "gate-01", gate: "WB01 in" });
    await api.setDeviceEnabled("gate/01", false);
    await api.rotateDeviceToken("gate-01");
    const calls = fetchFn.mock.calls as unknown as [string, RequestInit][];
    expect([calls[0]?.[0], calls[0]?.[1].method]).toEqual(["/api/edge/devices", "POST"]);
    expect(calls[0]?.[1].body).toBe(JSON.stringify({ id: "gate-01", gate: "WB01 in" }));
    expect([calls[1]?.[0], calls[1]?.[1].method, calls[1]?.[1].body]).toEqual([
      "/api/edge/devices/gate%2F01/enabled",
      "PUT",
      JSON.stringify({ enabled: false }),
    ]);
    expect([calls[2]?.[0], calls[2]?.[1].method]).toEqual(["/api/edge/devices/gate-01/token", "POST"]);
  });

  it("asks for statistics over a number of hours", async () => {
    const { api, fetchFn } = setup(reply(200, {}));
    await api.edgeStats();
    await api.edgeStats(168);
    const urls = (fetchFn.mock.calls as unknown as [string][]).map((c) => c[0]);
    expect(urls).toEqual(["/api/edge/stats", "/api/edge/stats?hours=168"]);
  });
});
