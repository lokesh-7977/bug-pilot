import { readToken } from "~/features/auth/session.server";

const REQUEST_HEADERS = ["accept", "content-type", "last-event-id", "range"];
const RESPONSE_HEADERS = [
  // Jumping inside a recording asks for parts of the file.
  "accept-ranges",
  "content-range",
  "cache-control",
  "content-disposition",
  "content-type",
  "x-accel-buffering",
  "x-content-type-options",
];

const problem = (status: number, detail: string) =>
  Response.json({ detail }, { status });

export function apiOrigin() {
  return process.env.BUGPILOT_API_URL || "http://127.0.0.1:8000";
}

/** For signing in, setting up and joining: requests of people who are not signed in yet. */
export const ANONYMOUS = Symbol("anonymous");

/** Send one request to the API with the signed-in person's token. Streams pass through unbuffered. */
export async function callApi(
  path: string,
  init: {
    method?: string;
    headers?: Headers;
    body?: BodyInit;
    signal?: AbortSignal;
  } = {},
  token: string | null | typeof ANONYMOUS = readToken(),
): Promise<Response> {
  if (!token) return problem(401, "Sign in to continue");
  const headers = new Headers();
  if (token !== ANONYMOUS) headers.set("authorization", `Bearer ${token}`);
  for (const name of REQUEST_HEADERS) {
    const value = init.headers?.get(name);
    if (value) headers.set(name, value);
  }
  let upstream: Response;
  try {
    upstream = await fetch(new URL(path, apiOrigin()), {
      method: init.method ?? "GET",
      headers,
      body: init.body,
      signal: init.signal,
      redirect: "manual",
    });
  } catch {
    return problem(
      502,
      "The BugPilot API is not responding. Check that its containers are running, then try again.",
    );
  }
  const passed = new Headers();
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) passed.set(name, value);
  }
  if (!passed.has("cache-control")) passed.set("cache-control", "no-store");
  return new Response(upstream.body, {
    status: upstream.status,
    headers: passed,
  });
}

const METHODS = new Set(["GET", "POST", "PUT", "PATCH", "DELETE"]);

/** Browser requests to /api/* arrive here. Cross-origin callers are refused in start.ts. */
export async function proxyToApi(request: Request): Promise<Response> {
  if (!METHODS.has(request.method)) return problem(405, "Method not allowed");
  const url = new URL(request.url);
  const hasBody =
    request.method !== "GET" && request.headers.has("content-type");
  return callApi(url.pathname.slice("/api".length) + url.search, {
    method: request.method,
    headers: request.headers,
    body: hasBody ? await request.arrayBuffer() : undefined,
    signal: request.signal,
  });
}
