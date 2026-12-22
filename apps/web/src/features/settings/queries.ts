import { queryOptions } from "@tanstack/react-query";
import { api, unwrap } from "~/shared/api/client";

export const capabilitiesQuery = queryOptions({
  queryKey: ["capabilities"],
  queryFn: () => unwrap(api.GET("/capabilities")),
  staleTime: 60_000,
});

export const usersQuery = queryOptions({
  queryKey: ["users"],
  queryFn: () => unwrap(api.GET("/users")),
});

export const toolTokensQuery = queryOptions({
  queryKey: ["me", "tokens"],
  queryFn: () => unwrap(api.GET("/me/tokens")),
});

/** What is saved for AI, GitHub and Qdrant. It never contains a key. */
export const connectionsQuery = queryOptions({
  queryKey: ["connections"],
  queryFn: () => unwrap(api.GET("/connections")),
});

/** Takes about two seconds, because the workers are asked. */
export const systemStatusQuery = queryOptions({
  queryKey: ["system-status"],
  queryFn: () => unwrap(api.GET("/status")),
  staleTime: 15_000,
});
