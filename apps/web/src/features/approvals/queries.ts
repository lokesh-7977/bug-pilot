import { queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { parseDate } from "~/shared/lib/format";

export type Approval = Schemas["ApprovalView"];

export const approvalsQuery = queryOptions({
  queryKey: ["approvals"],
  queryFn: () => unwrap(api.GET("/approvals")),
});

/** A proposal can only be approved, and an approval only used, before it expires. */
export const approvalStatus = (item: Approval, now: number) =>
  ["proposed", "approved"].includes(item.status) &&
  parseDate(item.expires_at).getTime() <= now
    ? "expired"
    : item.status;
