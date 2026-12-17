import {
  createCsrfMiddleware,
  createMiddleware,
  createStart,
} from "@tanstack/react-start";

const contentPolicy = (nonce: string) =>
  [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}'`,
    // React writes inline style attributes while rendering on the server.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

const securityHeaders = createMiddleware().server(async ({ next }) => {
  const nonce = crypto.randomUUID().replaceAll("-", "");
  const result = await next({ context: { nonce } });
  const { headers } = result.response;
  headers.set("x-content-type-options", "nosniff");
  headers.set("referrer-policy", "same-origin");
  headers.set("x-frame-options", "DENY");
  // Vite's development client injects inline scripts without a nonce.
  if (import.meta.env.PROD)
    headers.set("content-security-policy", contentPolicy(nonce));
  return result;
});

/**
 * Only our own pages may call the API proxy or a server function. SameSite cookies are not enough:
 * every port on localhost counts as the same site, including the site being tested.
 */
const sameOriginOnly = createCsrfMiddleware({
  filter: ({ request, handlerType }) =>
    handlerType === "serverFn" ||
    new URL(request.url).pathname.startsWith("/api/"),
  // "none" is a person opening the address themselves, such as a screenshot in a new tab.
  secFetchSite: ["same-origin", "none"],
});

export const startInstance = createStart(() => ({
  requestMiddleware: [securityHeaders, sameOriginOnly],
}));
