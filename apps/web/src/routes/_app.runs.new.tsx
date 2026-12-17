import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { useState } from "react";
import { z } from "zod";
import { ProjectDialog } from "~/features/projects/project-dialog";
import { projectsQuery } from "~/features/projects/queries";
import { JourneyForm } from "~/features/runs/journey-form";
import { MODE_KEYS, MODES } from "~/features/runs/modes";
import { NewRunForm } from "~/features/runs/new-run-form";
import { QuickScanForm } from "~/features/runs/quick-scan-form";
import { SavedTestsForm } from "~/features/runs/saved-tests-form";
import { capabilitiesQuery } from "~/features/settings/queries";
import { hostOf } from "~/shared/lib/format";
import { can } from "~/shared/ui/access";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Field, Select } from "~/shared/ui/field";
import { EmptyState, Page, PageHeader, Panel } from "~/shared/ui/layout";

export const Route = createFileRoute("/_app/runs/new")({
  validateSearch: z.object({
    project: z.string().optional().catch(undefined),
    mode: z.enum(MODE_KEYS).optional().catch(undefined),
  }),
  loader: ({ context }) =>
    Promise.all([
      context.queryClient.ensureQueryData(projectsQuery),
      context.queryClient.ensureQueryData(capabilitiesQuery),
    ]),
  head: () => ({ meta: [{ title: "New run | BugPilot" }] }),
  component: NewRun,
});

/** Stands for “no project yet”, which is enough for a quick scan. */
const NEW = "new";

function NewRun() {
  const { project: wanted, mode = "quick" } = Route.useSearch();
  const navigate = Route.useNavigate();
  const { data: all } = useSuspenseQuery(projectsQuery);
  const { data: setup } = useSuspenseQuery(capabilitiesQuery);
  const [adding, setAdding] = useState(false);
  const projects = all.filter((item) => can(item.role ?? "owner", "run"));
  const project =
    wanted === NEW || (!wanted && mode === "quick")
      ? undefined
      : (projects.find((item) => item.id === wanted) ?? projects[0]);
  const choose = (id: string) =>
    navigate({ search: (old) => ({ ...old, project: id }), replace: true });
  const missing = MODES[mode].ai && !setup.form_testing;

  return (
    <Page className="max-w-3xl">
      <PageHeader
        title="New run"
        description="BugPilot opens the site in a real browser and reports what it can prove."
      />
      <nav aria-label="Kind of run">
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {MODE_KEYS.map((key) => {
            const { label, hint, icon: Icon, ai } = MODES[key];
            return (
              <li key={key} className="grid">
                <Link
                  to="."
                  search={(old) => ({ ...old, mode: key })}
                  replace
                  data-chosen={key === mode || undefined}
                  className="grid content-start gap-1 rounded-lg border border-line-strong bg-surface p-4 transition-colors hover:bg-tint/60 data-chosen:border-ink data-chosen:shadow-[inset_0_0_0_1px_var(--ink)]"
                >
                  <span className="flex items-center gap-2 font-medium">
                    <Icon className="size-4 shrink-0" aria-hidden />
                    {label}
                    {key === mode && <span className="sr-only">, chosen</span>}
                  </span>
                  <span className="text-sm text-ink-2">{hint}</span>
                  {ai && !setup.form_testing && (
                    <span className="text-sm text-ink-3">
                      Needs an AI model, which is not set up
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      {(projects.length > 0 || mode !== "quick") && (
        <Field label="Project">
          {(control) => (
            <div className="flex gap-2">
              <Select
                {...control}
                className="flex-1"
                value={project?.id ?? NEW}
                onChange={(event) => choose(event.target.value)}
              >
                {(mode === "quick" || !project) && (
                  <option value={NEW}>
                    {mode === "quick" ? "Another address" : "Choose a project"}
                  </option>
                )}
                {projects.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} ({hostOf(item.url)})
                  </option>
                ))}
              </Select>
              {mode !== "quick" && (
                <Button onClick={() => setAdding(true)}>
                  <Plus aria-hidden />
                  Add project
                </Button>
              )}
            </div>
          )}
        </Field>
      )}

      {missing ? (
        <Panel>
          <EmptyState
            icon={MODES[mode].icon}
            title="This needs an AI model"
            action={
              <span className="flex flex-wrap justify-center gap-2">
                <Link
                  to="/integrations"
                  className={buttonStyle({ tone: "solid" })}
                >
                  Set up AI
                </Link>
                <Link
                  to="."
                  search={(old) => ({ ...old, mode: "quick" })}
                  className={buttonStyle()}
                >
                  Run a quick scan instead
                </Link>
              </span>
            }
          >
            {setup.form_testing_reason}
          </EmptyState>
        </Panel>
      ) : mode === "quick" ? (
        <QuickScanForm
          key={project?.id ?? NEW}
          project={project}
          signIn={setup.saved_sessions}
        />
      ) : (
        project && (
          <div key={`${project.id} ${mode}`}>
            {mode === "journey" && (
              <JourneyForm project={project} setup={setup} />
            )}
            {mode === "api" && <SavedTestsForm project={project} only="api" />}
            {mode === "regression" && <SavedTestsForm project={project} />}
            {(mode === "full" || mode === "custom") && (
              <NewRunForm project={project} setup={setup} mode={mode} />
            )}
          </div>
        )
      )}
      <ProjectDialog
        open={adding}
        onOpenChange={setAdding}
        onCreated={(created) => choose(created.id)}
      />
    </Page>
  );
}
