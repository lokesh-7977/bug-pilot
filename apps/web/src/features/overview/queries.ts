import { queryOptions } from "@tanstack/react-query";
import { api, unwrap } from "~/shared/api/client";

export const metricsQuery = queryOptions({
  queryKey: ["metrics"],
  queryFn: () => unwrap(api.GET("/metrics/summary")),
});
