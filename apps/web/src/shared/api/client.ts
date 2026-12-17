import { createIsomorphicFn } from "@tanstack/react-start";
import createClient from "openapi-fetch";
import type { components, paths } from "#contract";

export type Schemas = components["schemas"];

export class ApiError extends Error {
  override name = "ApiError";
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export const isSignedOut = (error: unknown) =>
  error instanceof ApiError && error.status === 401;

/** In the browser: same-origin proxy. While rendering on the server: straight to the API. */
const send = createIsomorphicFn()
  .server(async (request: Request) => {
    const { callApi } = await import("./upstream.server");
    const url = new URL(request.url);
    return callApi(url.pathname + url.search, {
      method: request.method,
      headers: request.headers,
    });
  })
  .client((request: Request) => fetch(request));

const baseUrl = createIsomorphicFn()
  .server(() => "http://api.internal")
  .client(() => "/api");

export const api = createClient<paths>({ baseUrl: baseUrl(), fetch: send });

function messageFrom(body: unknown, status: number) {
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => {
        const field = item.loc?.filter((part) => part !== "body").join(" ");
        return field ? `${field}: ${item.msg}` : item.msg;
      })
      .join(". ");
  }
  return status >= 500
    ? "The API failed to handle this request."
    : `Request failed (${status}).`;
}

/** Turn an openapi-fetch result into data, or throw an ApiError with a readable message. */
export async function unwrap<T>(
  pending: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await pending;
  if (!response.ok)
    throw new ApiError(response.status, messageFrom(error, response.status));
  return data as T;
}
