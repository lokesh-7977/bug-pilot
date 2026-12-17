import { afterEach, expect, it, vi } from "vitest";
import { ANONYMOUS, callApi } from "~/shared/api/upstream.server";

afterEach(() => vi.unstubAllGlobals());

it("asks to sign in without calling the API", async () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  expect((await callApi("/projects", {}, null)).status).toBe(401);
  expect(fetch).not.toHaveBeenCalled();
});

it("passes only known headers in both directions", async () => {
  const fetch = vi.fn().mockResolvedValue(
    new Response("[]", {
      headers: { "content-type": "application/json", "set-cookie": "a=b" },
    }),
  );
  vi.stubGlobal("fetch", fetch);
  const headers = new Headers({ cookie: "session=1", range: "bytes=0-1" });
  const response = await callApi("/projects", { headers }, "token");
  const sent = fetch.mock.calls[0]?.[1].headers as Headers;
  expect(sent.get("authorization")).toBe("Bearer token");
  expect(sent.get("range")).toBe("bytes=0-1");
  expect(sent.has("cookie")).toBe(false);
  expect(response.headers.has("set-cookie")).toBe(false);
  expect(response.headers.get("cache-control")).toBe("no-store");
});

it("sends no token for people who are joining, and explains an outage", async () => {
  const fetch = vi.fn().mockRejectedValue(new Error("refused"));
  vi.stubGlobal("fetch", fetch);
  const response = await callApi("/join", { method: "POST" }, ANONYMOUS);
  expect(fetch.mock.calls[0]?.[1].headers.has("authorization")).toBe(false);
  expect(response.status).toBe(502);
  expect((await response.json()).detail).toContain("not responding");
});
