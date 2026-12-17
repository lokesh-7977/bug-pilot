import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Layers, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { humanize, plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Input, Select } from "~/shared/ui/field";
import { EmptyState, Notice, Panel, Skeleton } from "~/shared/ui/layout";
import { toastError } from "~/shared/ui/toast";
import { HooksField, hooksOf } from "./hooks-field";
import { refreshTests, type Suite, suitesQuery, testsQuery } from "./queries";
import { RunTestsDialog } from "./run-tests-dialog";

const CATEGORIES: Suite["category"][] = [
  "smoke",
  "functional",
  "regression",
  "api",
  "authentication",
  "accessibility",
  "visual",
  "end_to_end",
];

export function SuitesPanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const suites = useQuery(suitesQuery(projectId));
  const tests = useQuery(testsQuery(projectId));
  const [editing, setEditing] = useState<Suite | "new" | null>(null);
  const [running, setRunning] = useState<Suite | null>(null);
  const [removing, setRemoving] = useState<Suite | null>(null);
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/suites/{suite_id}", {
          params: { path: { suite_id: id } },
        }),
      ),
    onSuccess: () => setRemoving(null),
    onError: toastError,
    onSettled: () => refreshTests(client, projectId),
  });
  if (suites.isPending || tests.isPending) return <Skeleton className="h-48" />;
  if (suites.error) return <Notice tone="error">{suites.error.message}</Notice>;
  if (tests.error) return <Notice tone="error">{tests.error.message}</Notice>;

  const add = (
    <Button needs="write" tone="solid" onClick={() => setEditing("new")}>
      <Plus aria-hidden />
      New suite
    </Button>
  );
  const testsOf = (suite: Suite) =>
    tests.data.filter(
      (item) => suite.case_ids.includes(item.id) && item.status === "approved",
    );

  return (
    <div className="grid gap-4">
      {suites.data.length > 0 && <div className="justify-self-end">{add}</div>}
      <Panel>
        {suites.data.length === 0 ? (
          <EmptyState
            icon={Layers}
            title="No suites yet"
            action={tests.data.length ? add : undefined}
          >
            {tests.data.length
              ? "Group saved tests, such as a short smoke test to run after every deployment."
              : "Save some tests first, then group them here."}
          </EmptyState>
        ) : (
          <ul>
            {suites.data.map((suite) => {
              const ready = testsOf(suite);
              const held = suite.case_ids.length - ready.length;
              return (
                <li
                  key={suite.id}
                  className="flex flex-wrap items-center justify-between gap-4 border-t border-line px-4 py-3 first:border-t-0"
                >
                  <div className="min-w-0">
                    <h2 className="font-medium">{suite.name}</h2>
                    <p className="text-sm text-ink-3">
                      {humanize(suite.category)},{" "}
                      {plural(suite.case_ids.length, "test")}
                      {held > 0 && `, ${held} not approved`}
                    </p>
                    {suite.description && (
                      <p className="text-ink-2">{suite.description}</p>
                    )}
                  </div>
                  <div className="flex gap-2">
                    <Button
                      needs="write"
                      tone="ghost"
                      size="icon"
                      aria-label={`Delete ${suite.name}`}
                      onClick={() => setRemoving(suite)}
                    >
                      <Trash2 aria-hidden />
                    </Button>
                    <Button
                      needs="write"
                      tone="ghost"
                      size="icon"
                      aria-label={`Edit ${suite.name}`}
                      onClick={() => setEditing(suite)}
                    >
                      <Pencil aria-hidden />
                    </Button>
                    <Button
                      needs="run"
                      disabled={!ready.length}
                      onClick={() => setRunning(suite)}
                    >
                      <Play aria-hidden />
                      Run
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
      {editing && (
        <SuiteDialog
          projectId={projectId}
          suite={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
      {running && (
        <RunTestsDialog
          projectId={projectId}
          suiteId={running.id}
          name={running.name}
          tests={testsOf(running)}
          open
          onOpenChange={() => setRunning(null)}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Delete ${removing?.name}?`}
        description="The tests in it stay."
        action="Delete suite"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </div>
  );
}

function SuiteDialog({
  projectId,
  suite,
  onClose,
}: {
  projectId: string;
  suite?: Suite;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const { data: tests = [] } = useQuery(testsQuery(projectId));
  const [hooks, setHooks] = useState(() => hooksOf(suite?.hooks));
  const save = useMutation({
    mutationFn: (values: FormData) => {
      const body = {
        name: String(values.get("name")).trim(),
        category: String(values.get("category")) as Suite["category"],
        description: String(values.get("description")).trim(),
        case_ids: values.getAll("test").map(String),
        hooks,
      };
      return suite
        ? unwrap(
            api.PUT("/suites/{suite_id}", {
              params: { path: { suite_id: suite.id } },
              body,
            }),
          )
        : unwrap(
            api.POST("/projects/{project_id}/suites", {
              params: { path: { project_id: projectId } },
              body,
            }),
          );
    },
    onSuccess: async () => {
      await refreshTests(client, projectId);
      onClose();
    },
  });
  return (
    <Dialog
      open
      onOpenChange={onClose}
      title={suite ? "Edit suite" : "New suite"}
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field label="Name">
          {(control) => (
            <Input
              {...control}
              name="name"
              required
              maxLength={100}
              defaultValue={suite?.name}
              placeholder="Smoke test"
            />
          )}
        </Field>
        <Field label="Kind">
          {(control) => (
            <Select
              {...control}
              name="category"
              defaultValue={suite?.category ?? "regression"}
            >
              {CATEGORIES.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Description (optional)">
          {(control) => (
            <Input
              {...control}
              name="description"
              maxLength={1000}
              defaultValue={suite?.description}
            />
          )}
        </Field>
        <fieldset className="grid gap-2">
          <legend className="mb-1.5 font-medium">Tests</legend>
          <div className="grid max-h-60 gap-2.5 overflow-y-auto rounded-sm border border-line-strong p-3">
            {tests.map((item) => (
              <Choice
                key={item.id}
                kind="checkbox"
                name="test"
                value={item.id}
                defaultChecked={suite?.case_ids.includes(item.id)}
                label={item.title}
              />
            ))}
          </div>
        </fieldset>
        <HooksField
          projectId={projectId}
          value={hooks}
          onChange={setHooks}
          hint="Once for each run of the suite, such as making a customer first and deleting it at the end."
        />
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={save.isPending}>
            Save suite
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
