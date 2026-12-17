import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { capabilitiesQuery } from "~/features/settings/queries";
import { api, unwrap } from "~/shared/api/client";
import { formatUsd, plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Notice, Panel, PanelHeader } from "~/shared/ui/layout";
import { toastError } from "~/shared/ui/toast";
import { mapQuery, refreshProject } from "./queries";

/** Two ways to close gaps: from what was seen, and from what was required. */
export function MakeTests({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const { data: map } = useQuery(mapQuery(projectId));
  const { data: setup } = useQuery(capabilitiesQuery);
  const params = { path: { project_id: projectId } };
  const onSettled = () => refreshProject(client, projectId);
  const pages = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/projects/{project_id}/map/tests", { params })),
    onSettled,
    onError: toastError,
  });
  const rules = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/projects/{project_id}/plan/suggest", {
          params,
          body: { requirement_ids: [] },
        }),
      ),
    onSettled,
  });
  if (!map || !setup) return null;

  const openPages = map.items.filter(
    (item) =>
      item.kind === "page" &&
      !item.hidden &&
      item.tests.length === 0 &&
      !item.path.includes("{") &&
      item.places.some((place) => place.source === "observed"),
  ).length;
  const openRules = map.untested_requirements.length;
  const finished = pages.data || rules.data;
  const made = (pages.data?.created ?? 0) + (rules.data?.created ?? 0);
  if (!openPages && !openRules && !finished) return null;

  return (
    <Panel>
      <PanelHeader
        title="Close the gaps"
        description="New tests wait for your approval before they run."
      />
      <div className="grid gap-4 p-4">
        {openPages > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-prose">
              {plural(openPages, "page")} without a test. BugPilot can write one
              for each that expects what it saw there.
            </p>
            <Button
              needs="write"
              pending={pages.isPending}
              onClick={() => pages.mutate()}
            >
              Make page tests
            </Button>
          </div>
        )}
        {openRules > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-prose">
              {plural(openRules, "requirement")} without a test.{" "}
              {setup.form_testing
                ? `${setup.model} can draft tests for up to 8 at a time, for at most ${formatUsd(setup.max_run_cost_usd)}.`
                : "Drafting them needs an AI model, which is not set up. You can write them yourself."}
            </p>
            {setup.form_testing && (
              <Button
                needs="write"
                pending={rules.isPending}
                onClick={() => rules.mutate()}
              >
                Draft with AI
              </Button>
            )}
          </div>
        )}
        {rules.error && <Notice tone="error">{rules.error.message}</Notice>}
        {finished && (
          <Notice>
            {made ? `${plural(made, "test")} made. ` : "No test was made."}
            {made > 0 && (
              <Link
                to="/projects/$projectId"
                params={{ projectId }}
                search={{ tab: "tests" }}
                className="font-medium underline underline-offset-4"
              >
                Read and approve
              </Link>
            )}
          </Notice>
        )}
        {rules.data && rules.data.unclear.length > 0 && (
          <Notice tone="warning">
            <p className="font-medium">These need an answer from you first:</p>
            <ul className="mt-1 list-disc pl-5">
              {rules.data.unclear.map((item) => (
                <li key={item.requirement + item.question}>
                  {item.requirement}: {item.question}
                </li>
              ))}
            </ul>
          </Notice>
        )}
        {rules.data && rules.data.discarded.length > 0 && (
          <details className="text-sm text-ink-2">
            <summary className="cursor-pointer">
              {plural(rules.data.discarded.length, "draft")} left out
            </summary>
            <ul className="mt-1 list-disc pl-5">
              {rules.data.discarded.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </Panel>
  );
}
