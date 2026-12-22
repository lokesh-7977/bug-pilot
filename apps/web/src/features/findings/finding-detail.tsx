import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Download, ExternalLink, Sparkles } from "lucide-react";
import { type FormEvent, type ReactNode, useRef, useState } from "react";
import { approvalsQuery } from "~/features/approvals/queries";
import { splitEvidence } from "~/features/runs/model";
import {
  type AuditObservation,
  artifactUrl,
  type Finding,
  type FormInfo,
  refreshRuns,
} from "~/features/runs/queries";
import { OutcomeMessages, Shot, ValueList } from "~/features/runs/test-detail";
import { capabilitiesQuery } from "~/features/settings/queries";
import { Recording } from "~/features/tests/evidence";
import { api, unwrap } from "~/shared/api/client";
import { humanize, pagePath, plural } from "~/shared/lib/format";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Field, Input, Select } from "~/shared/ui/field";
import { Code, Notice } from "~/shared/ui/layout";
import {
  SEVERITY_ORDER,
  type Severity,
  SeverityMark,
  Status,
} from "~/shared/ui/status";
import { toast, toastError } from "~/shared/ui/toast";
import { recordOfQuery } from "./queries";

export const Section = ({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) => (
  <section className="grid gap-2.5 border-t border-line pt-5">
    <h3 className="font-medium">{title}</h3>
    {children}
  </section>
);

/** How sure the result is, in a sentence. This difference is the point of the product. */
function proofOf(finding: Finding) {
  const attempts = Number(finding.verification?.attempts ?? 0);
  const reproduced = Number(finding.verification?.reproductions ?? 0);
  switch (finding.status) {
    case "verified":
      return "BugPilot saw this, started over in a clean browser, and saw it again.";
    case "intermittent":
      return `It came back in only ${reproduced} of ${plural(attempts, "repeat check")}, so it does not happen every time.`;
    case "needs_review":
      return "The result depends on what the page is meant to do. A person has to decide.";
    default:
      return attempts
        ? "It did not come back when BugPilot repeated the steps. Treat it as a hint, not a bug."
        : "Not repeated yet. Treat it as a hint, not a bug.";
  }
}

export function FindingDetail(props: {
  runId: string;
  projectId: string;
  finding: Finding;
  form?: FormInfo;
}) {
  const { runId, projectId, finding } = props;
  const { data: record } = useQuery(recordOfQuery(projectId, finding.id));
  return (
    <article className="grid gap-5">
      <header className="grid gap-3">
        <h2 className="display text-[1.625rem] leading-tight">
          {finding.title}
        </h2>
        <div className="flex flex-wrap gap-x-5 gap-y-1.5">
          <Status status={finding.status} className="font-medium" />
          <SeverityMark severity={finding.severity} />
          <span className="text-ink-2">{humanize(finding.category)}</span>
        </div>
        <p className="max-w-prose text-ink-2">{proofOf(finding)}</p>
        {record && (
          <Link
            to="/findings/$findingId"
            params={{ findingId: record.id }}
            hash="fix"
            className={buttonStyle({ className: "justify-self-start" })}
          >
            <Sparkles aria-hidden />
            Fix with AI
          </Link>
        )}
      </header>
      <FindingFacts {...props} />
      <ReviewForm key={finding.id} runId={runId} finding={finding} />
      {finding.status === "verified" && (
        <ProposeIssue runId={runId} findingId={finding.id} />
      )}
    </article>
  );
}

/** What was expected, what happened and the proof, as one run recorded it. */
export function FindingFacts({
  runId,
  finding,
  form,
}: {
  runId: string;
  finding: Finding & { screenshots?: string[] };
  form?: FormInfo;
}) {
  const { outcomes, observations } = splitEvidence(finding);
  const video = useRef<HTMLVideoElement>(null);
  const shots = [
    ...new Set([
      ...finding.evidence.flatMap((item) => item.screenshot || []),
      ...(finding.screenshots ?? []),
    ]),
  ];
  const pages = finding.affected_pages?.length
    ? finding.affected_pages
    : [finding.page_url ?? ""];

  return (
    <>
      <dl className="grid gap-4 sm:grid-cols-2">
        <div className="grid content-start gap-1">
          <dt className="text-sm text-ink-3">Expected</dt>
          <dd className="[overflow-wrap:anywhere]">{finding.expected}</dd>
        </div>
        <div className="grid content-start gap-1">
          <dt className="text-sm text-ink-3">What happened</dt>
          <dd className="[overflow-wrap:anywhere]">{finding.actual}</dd>
        </div>
      </dl>

      <Section
        title={
          pages.length > 1 ? `On ${plural(pages.length, "page")}` : "Where"
        }
      >
        <ul className="flex flex-wrap gap-2">
          {pages.map((page) => (
            <li key={page}>
              <Code>{pagePath(page)}</Code>
            </li>
          ))}
        </ul>
        {finding.viewport && (
          <p className="text-ink-2">At {finding.viewport} size.</p>
        )}
      </Section>

      {finding.reproduction_steps && finding.reproduction_steps.length > 0 && (
        <Section title="Steps to see it yourself">
          <ol className="grid list-decimal gap-1.5 pl-5 marker:text-ink-3">
            {finding.reproduction_steps.map((step) => (
              <li key={step} className="pl-1 [overflow-wrap:anywhere]">
                {step}
              </li>
            ))}
          </ol>
        </Section>
      )}

      {finding.video_file && (
        <Section title="Watch it happen">
          <Recording
            runId={runId}
            name={finding.video_file}
            video={video}
            note="Recorded while BugPilot repeated the steps in a clean browser."
          />
        </Section>
      )}

      {finding.dataset && (
        <Section title="Values used">
          <ValueList dataset={finding.dataset} form={form} />
        </Section>
      )}

      <Section title="Evidence">
        {observations[0] && <ObservationFacts item={observations[0]} />}
        {outcomes[0] && <OutcomeMessages outcome={outcomes[0]} />}
        {shots.length > 0 && (
          <div className="grid gap-4 sm:grid-cols-2">
            {shots.map((name, index) => (
              <figure key={name} className="grid content-start gap-1.5">
                <Shot
                  runId={runId}
                  name={name}
                  alt={
                    index === 0 ? "When first seen" : `Repeat check ${index}`
                  }
                />
                <figcaption className="text-sm text-ink-3">
                  {index === 0
                    ? "First seen"
                    : `Repeat check ${index}, clean browser`}
                </figcaption>
              </figure>
            ))}
          </div>
        )}
        <p className="text-sm text-ink-3">Rule used: {finding.source}</p>
      </Section>

      {(finding.regression_file ||
        finding.trace_file ||
        finding.video_file) && (
        <Section title="Files">
          <div className="flex flex-wrap gap-2">
            {finding.regression_file && (
              <a
                href={artifactUrl(runId, finding.regression_file)}
                download
                className={buttonStyle()}
              >
                <Download aria-hidden />
                Regression test
              </a>
            )}
            {finding.video_file && (
              <a
                href={artifactUrl(runId, finding.video_file)}
                download
                className={buttonStyle()}
              >
                <Download aria-hidden />
                Video
              </a>
            )}
            {finding.trace_file && (
              <a
                href={artifactUrl(runId, finding.trace_file)}
                download
                className={buttonStyle()}
              >
                <Download aria-hidden />
                Playwright trace
              </a>
            )}
          </div>
          {finding.regression_status === "failed_as_expected" && (
            <p className="text-ink-2">
              BugPilot ran this test once. It fails now, as it should, and
              passes when the bug is fixed.
            </p>
          )}
        </Section>
      )}
    </>
  );
}

function ObservationFacts({ item }: { item: AuditObservation }) {
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5">
      <dt className="text-ink-3">Check</dt>
      <dd>
        {item.help_url ? (
          <a
            href={item.help_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 underline underline-offset-4"
          >
            {humanize(item.rule)}
            <ExternalLink className="size-3.5" aria-hidden />
            <span className="sr-only">(opens in a new tab)</span>
          </a>
        ) : (
          humanize(item.rule)
        )}
      </dd>
      {item.target && (
        <>
          <dt className="text-ink-3">Element</dt>
          <dd>
            <Code>{item.target}</Code>
          </dd>
        </>
      )}
      {(item.occurrences ?? 1) > 1 && (
        <>
          <dt className="text-ink-3">Found</dt>
          <dd>{plural(item.occurrences ?? 1, "time")} on the page</dd>
        </>
      )}
    </dl>
  );
}

function ReviewForm({ runId, finding }: { runId: string; finding: Finding }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const save = useMutation({
    mutationFn: (body: { severity: Severity; note: string }) =>
      unwrap(
        api.PATCH("/runs/{run_id}/findings/{finding_id}", {
          params: { path: { run_id: runId, finding_id: finding.id } },
          body,
        }),
      ),
    onSuccess: async () => {
      // A new severity can move this finding in the list. Keep it open when that happens.
      await navigate({
        to: "/runs/$runId",
        params: { runId },
        search: { view: "findings", finding: finding.id },
        replace: true,
        resetScroll: false,
      });
      await refreshRuns(client);
      toast("Severity saved");
    },
    onError: toastError,
  });
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    save.mutate({
      severity: values.get("severity") as Severity,
      note: String(values.get("note")).trim(),
    });
  };
  return (
    <Section title="Your judgement">
      {finding.review && (
        <p className="text-ink-2">
          {finding.review.reviewed_by} changed this from{" "}
          {finding.review.previous_severity} to {finding.review.severity}
          {finding.review.note && `: ${finding.review.note}`}
        </p>
      )}
      <form
        onSubmit={submit}
        className="grid items-end gap-3 sm:grid-cols-[11rem_minmax(0,1fr)_auto]"
      >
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
          {(control) => (
            <Input
              {...control}
              name="note"
              maxLength={500}
              defaultValue={finding.review?.note}
            />
          )}
        </Field>
        <Button needs="write" type="submit" pending={save.isPending}>
          Save
        </Button>
      </form>
    </Section>
  );
}

export function ProposeIssue({
  runId,
  findingId,
}: {
  runId: string;
  findingId: string;
}) {
  const client = useQueryClient();
  const { data: setup } = useQuery(capabilitiesQuery);
  const repositories = setup?.github_repositories ?? [];
  const [repository, setRepository] = useState("");
  const chosen = repository || repositories[0];
  const propose = useMutation({
    mutationFn: (target: string) =>
      unwrap(
        api.POST("/runs/{run_id}/findings/{finding_id}/issue-proposals", {
          params: { path: { run_id: runId, finding_id: findingId } },
          body: { repository: target },
        }),
      ),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: approvalsQuery.queryKey }),
  });
  if (!chosen) return null;

  return (
    <Section title="GitHub issue">
      {propose.isSuccess ? (
        <Notice>
          The draft is ready. Nothing is posted until it is approved.{" "}
          <Link
            to="/approvals"
            className="font-medium underline underline-offset-4"
          >
            Review the draft
          </Link>
        </Notice>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="Repository"
            className="w-64"
            value={chosen}
            onChange={(event) => setRepository(event.target.value)}
          >
            {repositories.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </Select>
          <Button
            needs="write"
            pending={propose.isPending}
            onClick={() => propose.mutate(chosen)}
          >
            Draft an issue
          </Button>
        </div>
      )}
      {propose.error && <Notice tone="error">{propose.error.message}</Notice>}
    </Section>
  );
}
