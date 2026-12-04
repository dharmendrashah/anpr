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
});
