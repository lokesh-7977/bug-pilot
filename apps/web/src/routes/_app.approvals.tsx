import {
  useMutation,
  useQueryClient,
  useSuspenseQuery,
} from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { ExternalLink, GitPullRequestArrow } from "lucide-react";
import {
  type Approval,
  approvalStatus,
  approvalsQuery,
} from "~/features/approvals/queries";
import { meQuery } from "~/features/auth/queries";
import { api, unwrap } from "~/shared/api/client";
import { useNow } from "~/shared/lib/hooks";
import { Button } from "~/shared/ui/button";
import {
  EmptyState,
  Notice,
  Page,
  PageHeader,
  Panel,
} from "~/shared/ui/layout";
import { Status } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";

export const Route = createFileRoute("/_app/approvals")({
  loader: ({ context }) => context.queryClient.ensureQueryData(approvalsQuery),
  head: () => ({ meta: [{ title: "Approvals | BugPilot" }] }),
  component: Approvals,
});

function Approvals() {
  const { data: approvals } = useSuspenseQuery(approvalsQuery);
  const { data: me } = useSuspenseQuery(meQuery);
  return (
    <Page className="max-w-4xl">
      <PageHeader
        title="Approvals"
        description="Issue drafts. Nothing is posted to GitHub before an operator approves the exact text."
      />
      {approvals.length === 0 ? (
        <Panel>
          <EmptyState icon={GitPullRequestArrow} title="Nothing to decide">
            Draft an issue from a verified bug, and it waits here.
          </EmptyState>
        </Panel>
      ) : (
        <ul className="grid gap-5">
          {approvals.map((item) => (
            <li key={item.id}>
              <ApprovalCard item={item} operator={me.operator} />
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}

type Action = "approve" | "reject" | "execute" | "reconcile";
const DONE: Record<Action, string> = {
  approve: "Draft approved",
  reject: "Draft rejected",
  execute: "Issue created",
  reconcile: "Checked GitHub again",
};

function ApprovalCard({
  item,
  operator,
}: {
  item: Approval;
  operator: boolean;
}) {
  const client = useQueryClient();
  const status = approvalStatus(item, useNow(10_000));
  const draft = item.payload as { title?: string; body?: string };
  const { url: link } = item.result as { url?: string };
  const params = { path: { approval_id: item.id } };

  const act = useMutation({
    mutationFn: (action: Action): Promise<unknown> => {
      if (action === "execute")
        return unwrap(api.POST("/approvals/{approval_id}/execute", { params }));
      if (action === "reconcile") {
        return unwrap(
          api.POST("/approvals/{approval_id}/reconcile", { params }),
        );
      }
      return unwrap(
        api.POST("/approvals/{approval_id}/decision", {
          params,
          // The digest ties the decision to the text shown here, not to a later version of it.
          body: { digest: item.digest, approve: action === "approve" },
        }),
      );
    },
    onSuccess: (_, action) => toast(DONE[action]),
    onError: toastError,
    onSettled: () =>
      client.invalidateQueries({ queryKey: approvalsQuery.queryKey }),
  });
  const button = (
    action: Action,
    label: string,
    tone: "solid" | "quiet" = "quiet",
  ) => (
    <Button
      tone={tone}
      pending={act.isPending && act.variables === action}
      disabled={act.isPending}
      onClick={() => act.mutate(action)}
    >
      {label}
    </Button>
  );

  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-4 py-3">
        <Status status={status} className="font-medium" />
        <span className="text-sm text-ink-3">
          For <span className="font-mono">{item.repository}</span>
          {["proposed", "approved"].includes(status) && (
            <>
              , expires <Time value={item.expires_at} />
            </>
          )}
        </span>
      </div>
      <div className="grid gap-4 p-4">
        <h2 className="font-medium [overflow-wrap:anywhere]">{draft.title}</h2>
        <pre
          // Long drafts scroll, and that has to work without a mouse.
          // biome-ignore lint/a11y/noNoninteractiveTabindex: see above
          tabIndex={0}
          className="max-h-72 overflow-auto whitespace-pre-wrap rounded-md bg-tint p-3 font-mono text-sm [overflow-wrap:anywhere]"
        >
          {draft.body}
        </pre>
        {status === "uncertain" && (
          <Notice tone="warning">
            GitHub did not answer clearly, so the issue may or may not exist.
            Check before trying anything else.
          </Notice>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {operator && status === "proposed" && (
            <>
              {button("approve", "Approve draft", "solid")}
              {button("reject", "Reject")}
            </>
          )}
          {operator &&
            status === "approved" &&
            button("execute", "Create issue on GitHub", "solid")}
          {operator &&
            status === "uncertain" &&
            button("reconcile", "Check GitHub")}
          {!operator && status === "proposed" && (
            <p className="text-ink-2">An operator has to decide this.</p>
          )}
          {link && (
            <a
              href={link}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 underline underline-offset-4"
            >
              Open the issue
              <ExternalLink className="size-3.5" aria-hidden />
              <span className="sr-only">(opens in a new tab)</span>
            </a>
          )}
          <Link
            to="/runs/$runId"
            params={{ runId: item.run_id }}
            search={{ view: "findings", finding: item.finding_id }}
            className="ml-auto text-ink-2 underline underline-offset-4 hover:text-ink"
          >
            See the finding
          </Link>
        </div>
      </div>
    </Panel>
  );
}
