import { createFileRoute } from "@tanstack/react-router";
import { proxyToApi } from "~/shared/api/upstream.server";

export const Route = createFileRoute("/api/$")({
  server: { handlers: { ANY: ({ request }) => proxyToApi(request) } },
});
