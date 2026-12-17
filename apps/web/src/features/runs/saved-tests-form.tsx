import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { FlaskConical } from "lucide-react";
import { useState } from "react";
import type { Project } from "~/features/projects/queries";
import { suitesQuery, testsQuery } from "~/features/tests/queries";
import { RunTestsDialog } from "~/features/tests/run-tests-dialog";
import { plural } from "~/shared/lib/format";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Field, Select } from "~/shared/ui/field";
import { EmptyState, Notice, Panel, Skeleton } from "~/shared/ui/layout";

/** Runs approved tests: all of them, one suite, or only those of the API. */
export function SavedTestsForm({
  project,
  only,
}: {
  project: Project;
  only?: "api";
}) {
  const tests = useQuery(testsQuery(project.id));
  const { data: suites = [] } = useQuery(suitesQuery(project.id));
  const [suiteId, setSuiteId] = useState("");
  const [open, setOpen] = useState(false);
  if (tests.isPending) return <Skeleton className="h-40" />;
  if (tests.error) return <Notice tone="error">{tests.error.message}</Notice>;

  const suite = only ? undefined : suites.find((item) => item.id === suiteId);
  const approved = tests.data.filter(
    (item) => item.status === "approved" && (!only || item.kind === only),
  );
  const chosen = suite
    ? approved.filter((item) => suite.case_ids.includes(item.id))
    : approved;
  const drafts = tests.data.filter(
    (item) => item.status === "draft" && (!only || item.kind === only),
  ).length;

  if (!approved.length) {
    return (
      <Panel>
        <EmptyState
          icon={FlaskConical}
          title={only ? "No approved API tests yet" : "No approved tests yet"}
          action={
            <Link
              to="/projects/$projectId"
              params={{ projectId: project.id }}
              search={{ tab: drafts ? "tests" : only ? "apis" : "tests" }}
              className={buttonStyle({ tone: "solid" })}
            >
              {drafts
                ? `Review ${plural(drafts, "draft")}`
                : only
                  ? "Add an API specification"
                  : "Open saved tests"}
            </Link>
          }
        >
          {drafts
            ? "Drafts only run after someone approved them."
            : only
              ? "Add an OpenAPI file and BugPilot writes the tests, or write them yourself."
              : "Start with a quick scan. Each finding can be saved as a test."}
        </EmptyState>
      </Panel>
    );
  }
  const name = suite?.name ?? (only ? "All API tests" : "All approved tests");
  return (
    <div className="grid gap-6">
      {!only && suites.length > 0 && (
        <Field label="Which tests">
          {(control) => (
            <Select
              {...control}
              value={suiteId}
              onChange={(event) => setSuiteId(event.target.value)}
            >
              <option value="">All approved tests ({approved.length})</option>
              {suites.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
      )}
      <ul className="max-h-72 overflow-y-auto rounded-lg border border-line">
        {chosen.map((item) => (
          <li
            key={item.id}
            className="border-t border-line px-4 py-2 first:border-t-0"
          >
            {item.title}
          </li>
        ))}
        {chosen.length === 0 && (
          <li className="px-4 py-2 text-ink-2">
            No test of this suite is approved.
          </li>
        )}
      </ul>
      <Button
        tone="solid"
        size="lg"
        className="justify-self-start"
        disabled={!chosen.length}
        onClick={() => setOpen(true)}
      >
        Choose where to run
      </Button>
      <RunTestsDialog
        projectId={project.id}
        name={name}
        tests={chosen}
        suiteId={suite?.id}
        open={open}
        onOpenChange={setOpen}
      />
    </div>
  );
}
