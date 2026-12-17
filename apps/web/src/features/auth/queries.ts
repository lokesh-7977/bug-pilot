import { queryOptions } from "@tanstack/react-query";
import { api, unwrap } from "~/shared/api/client";

export const meQuery = queryOptions({
  queryKey: ["me"],
  queryFn: () => unwrap(api.GET("/me")),
  staleTime: 5 * 60_000,
});
