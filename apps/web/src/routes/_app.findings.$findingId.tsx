import {
  useMutation,
  useQueryClient,
  useSuspenseQuery,
} from "@tanstack/react-query";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import {
  Download,
  FlaskConical,
  MessageSquare,
  RotateCw,
  Sparkles,
  UserRound,
} from "lucide-react";
import { type FormEvent, useState } from "react";
import {
  FindingFacts,
  ProposeIssue,
  Section,
} from "~/features/findings/finding-detail";
import { FixPanel } from "~/features/findings/fix-panel";
import {
  type FindingRecordDetail,
  findingQuery,
} from "~/features/findings/queries";
import { VerifyDialog } from "~/features/findings/verify-dialog";
import { CommentForm, WorkPanel } from "~/features/findings/work-panel";
import { ProjectRole } from "~/features/projects/project-role";
import type { Finding } from "~/features/runs/queries";
import { refreshTests } from "~/features/tests/queries";
import { ApiError, api, unwrap } from "~/shared/api/client";
import { downloadText } from "~/shared/lib/download";
import { humanize, plural } from "~/shared/lib/format";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Field, Input, Select } from "~/shared/ui/field";
import {
  Notice,
  Page,
  PageHeader,
  Panel,
  PanelHeader,
} from "~/shared/ui/layout";
import {
  SEVERITY_ORDER,
  SeverityMark,
  Status,
  StatusIcon,
  statusLook,
} from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";

export const Route = createFileRoute("/_app/findings/$findingId")({
  loader: async ({ context, params }) => {
    try {
      return await context.queryClient.ensureQueryData(
        findingQuery(params.findingId),
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) throw notFound();
      throw error;
    }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.title ?? "Finding"} | BugPilot` }],
  }),
  component: FindingPage,
});

const MEANING: Record<FindingRecordDetail["status"], string> = {
  verified:
    "BugPilot saw this, started over in a clean browser, and saw it again.",
  reopened: "This was fixed before, and then it was seen again.",
  intermittent: "It comes back only some of the time.",
  suspected: "Seen once and not proven yet. Treat it as a hint, not a bug.",
  inconclusive:
    "The result depends on what the page is meant to do. A person has to decide.",
  not_reproduced: "It did not come back when BugPilot repeated the steps.",
  resolved: "Its test passed, or a person marked it as fixed.",
  false_positive: "A person decided that this is not a bug.",
  ignored: "A person decided to leave this as it is.",
};
const CLOSED = new Set(["resolved", "false_positive", "ignored"]);

function FindingPage() {
  const { findingId } = Route.useParams();
  const { data: finding } = useSuspenseQuery(findingQuery(findingId));
  const client = useQueryClient();
  const [verifying, setVerifying] = useState(false);
  const runId = String(finding.data.run_id ?? finding.last_run_id);
  const id = { params: { path: { finding_id: finding.id } } };

  const keep = useMutation({
    mutationFn: () => unwrap(api.POST("/findings/{finding_id}/test", id)),
    onSuccess: async () => {
      toast("Test saved");
      await Promise.all([
        client.invalidateQueries({ queryKey: ["findings"] }),
        refreshTests(client, finding.project_id),
      ]);
    },
    onError: toastError,
  });
  const context = useMutation({
    mutationFn: () => unwrap(api.GET("/findings/{finding_id}/fix-context", id)),
    onSuccess: (data) =>
      downloadText(
        `finding-${finding.id.slice(0, 8)}.json`,
        "application/json",
        JSON.stringify(data, null, 2),
      ),
    onError: toastError,
  });

  return (
    <ProjectRole projectId={finding.project_id}>
      <Page>
        <PageHeader
          title={finding.title}
          description={
            <span className="flex flex-wrap items-center gap-x-5 gap-y-1.5 pt-1">
              <Status
                status={finding.status}
                className="font-medium text-ink"
              />
              <SeverityMark severity={finding.severity} />
              <span>{humanize(finding.category)}</span>
              <Link
                to="/projects/$projectId"
                params={{ projectId: finding.project_id }}
                search={{ tab: "findings" }}
                className="underline underline-offset-4 hover:text-ink"
              >
                {finding.project_name}
              </Link>
            </span>
          }
          actions={
            <>
              <a href="#fix" className={buttonStyle()}>
                <Sparkles aria-hidden />
                Fix with AI
              </a>
              {finding.case_id ? (
                <Link
                  to="/tests/$testId"
                  params={{ testId: finding.case_id }}
                  className={buttonStyle()}
                >
                  <FlaskConical aria-hidden />
                  Open test
                </Link>
              ) : (
                finding.can_save_test && (
                  <Button
                    needs="write"
                    pending={keep.isPending}
                    onClick={() => keep.mutate()}
                  >
                    {!keep.isPending && <FlaskConical aria-hidden />}
                    Save as test
                  </Button>
                )
              )}
              {finding.can_save_test && (
                <Button
                  needs="run"
                  tone="solid"
                  onClick={() => setVerifying(true)}
                >
                  <RotateCw aria-hidden />
                  Check again
                </Button>
              )}
            </>
          }
        />
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_21rem]">
          <div className="grid min-w-0 gap-6">
            <Panel className="p-5 sm:p-6">
              <article className="grid gap-5">
                <p className="max-w-prose text-ink-2">
                  {MEANING[finding.status]}
                </p>
                <FindingFacts
                  runId={runId}
                  finding={finding.data as unknown as Finding}
                />
                {!finding.can_save_test && (
                  <Notice>
                    BugPilot cannot repeat this one by itself. Follow the steps
                    after the fix, then mark it as fixed.
                  </Notice>
                )}
                {finding.data.status === "verified" &&
                  !CLOSED.has(finding.status) && (
                    <ProposeIssue
                      runId={runId}
                      findingId={String(finding.data.id)}
                    />
                  )}
                <Decide
                  key={finding.status + finding.severity}
                  finding={finding}
                />
              </article>
            </Panel>
            <FixPanel finding={finding} />
          </div>
          <div className="grid min-w-0 gap-6">
            <WorkPanel finding={finding} onCheck={() => setVerifying(true)} />
            <Panel>
              <PanelHeader
                title="History"
                description={`Seen ${plural(finding.occurrences, "time")}`}
              />
              <CommentForm findingId={finding.id} />
              <ol>
                {finding.history.map((item) => (
                  <li
                    key={item.id}
                    className="flex gap-2.5 border-t border-line px-4 py-2.5 first:border-t-0"
                  >
                    <EventIcon item={item} />
                    <div className="min-w-0">
                      <p>
                        <span className="font-medium">
                          {item.kind === "status"
                            ? statusLook(item.status).label
                            : item.kind === "comment"
                              ? "Comment"
                              : "Work"}
                        </span>
                        {item.actor !== "bugpilot" && ` by ${item.actor}`}
                      </p>
                      {item.note && (
                        <p className="whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">
                          {item.note}
                        </p>
                      )}
                      <p className="text-sm text-ink-3">
                        <Time value={item.created_at} />
                        {item.run_id && (
                          <>
                            {", "}
                            <Link
                              to="/runs/$runId"
                              params={{ runId: item.run_id }}
                              className="underline underline-offset-4 hover:text-ink"
                            >
                              open run
                            </Link>
                          </>
                        )}
                      </p>
                    </div>
                  </li>
                ))}
              </ol>
            </Panel>
            <Button
              tone="ghost"
              size="sm"
              className="justify-self-start"
              pending={context.isPending}
              onClick={() => context.mutate()}
              title="For your own scripts"
            >
              {!context.isPending && <Download aria-hidden />}
              Everything about this finding as JSON
            </Button>
          </div>
        </div>
        {verifying && (
          <VerifyDialog finding={finding} onClose={() => setVerifying(false)} />
        )}
      </Page>
    </ProjectRole>
  );
}

function EventIcon({ item }: { item: FindingRecordDetail["history"][number] }) {
  if (item.kind === "status")
    return <StatusIcon status={item.status} className="mt-0.5" />;
  const Icon = item.kind === "comment" ? MessageSquare : UserRound;
  return <Icon className="mt-0.5 size-4 shrink-0 text-ink-3" aria-hidden />;
}

function Decide({ finding }: { finding: FindingRecordDetail }) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (body: {
      status: "false_positive" | "ignored" | "resolved" | "reopened" | null;
      severity: FindingRecordDetail["severity"];
      note: string;
    }) =>
      unwrap(
        api.PATCH("/findings/{finding_id}", {
          params: { path: { finding_id: finding.id } },
          body,
        }),
      ),
    onSuccess: async () => {
      toast("Decision saved");
      await client.invalidateQueries({ queryKey: ["findings"] });
    },
    onError: toastError,
  });
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    save.mutate({
      status: (String(values.get("status")) || null) as "resolved" | null,
      severity: String(
        values.get("severity"),
      ) as FindingRecordDetail["severity"],
      note: String(values.get("note")),
    });
  };
  return (
    <Section title="Your decision">
      <form
        onSubmit={submit}
        className="grid items-end gap-3 sm:grid-cols-[11rem_10rem_minmax(0,1fr)_auto]"
      >
        <Field label="Status">
          {(control) => (
            <Select {...control} name="status" defaultValue="">
              <option value="">
                Keep: {statusLook(finding.status).label.toLowerCase()}
              </option>
              {CLOSED.has(finding.status) ? (
                <option value="reopened">Open it again</option>
              ) : (
                <>
                  {!finding.can_save_test && (
                    <option value="resolved">Fixed</option>
                  )}
                  <option value="false_positive">Not a bug</option>
                  <option value="ignored">Leave as it is</option>
                </>
              )}
            </Select>
          )}
        </Field>
        <Field label="Severity">
          {(control) => (
            <Select
              {...control}
              name="severity"
              defaultValue={finding.severity}
            >
              {SEVERITY_ORDER.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Why (optional)">
          {(control) => <Input {...control} name="note" maxLength={500} />}
        </Field>
        <Button needs="write" type="submit" pending={save.isPending}>
          Save
        </Button>
      </form>
    </Section>
  );
}
