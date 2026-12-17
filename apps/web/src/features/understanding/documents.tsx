import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { knowledgeQuery } from "~/features/projects/queries";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Field, Input, Textarea } from "~/shared/ui/field";
import { Notice, Panel, PanelHeader } from "~/shared/ui/layout";
import { toastError } from "~/shared/ui/toast";
import { asForm, type Requirement, refreshProject } from "./queries";

export function Documents({
  projectId,
  requirements,
}: {
  projectId: string;
  requirements: Requirement[];
}) {
  const client = useQueryClient();
  const indexed = useQuery(knowledgeQuery(projectId));
  const [removing, setRemoving] = useState<string | null>(null);
  const onSettled = () => refreshProject(client, projectId);
  const params = { path: { project_id: projectId } };
  const add = useMutation({
    mutationFn: (values: FormData) => {
      const picked = values.get("file");
      const file = picked instanceof File && picked.size ? picked : null;
      const text = String(values.get("text")).trim();
      if (!file && !text) throw new Error("Choose a file or paste the text");
      const name = String(values.get("name")).trim() || file?.name || "Notes";
      return unwrap(
        api.POST("/projects/{project_id}/documents", {
          params,
          ...asForm({ file: file ?? new File([text], "notes.md"), name }),
        }),
      );
    },
    onSettled,
  });
  const remove = useMutation({
    mutationFn: (source: string) =>
      unwrap(
        api.DELETE("/projects/{project_id}/documents", {
          params: { ...params, query: { source } },
        }),
      ),
    onSuccess: () => setRemoving(null),
    onError: toastError,
    onSettled,
  });

  const counts = new Map<string, number>(
    indexed.data?.map((item) => [item.source, 0]),
  );
  for (const row of requirements)
    if (row.source) counts.set(row.source, (counts.get(row.source) ?? 0) + 1);
  const result = add.data;

  return (
    <div className="grid gap-6">
      <Panel>
        <PanelHeader title="Add a document" />
        <form
          className="grid gap-4 p-4"
          onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            const form = event.currentTarget;
            add.mutate(new FormData(form), { onSuccess: () => form.reset() });
          }}
        >
          <Field
            label="File"
            hint="PDF, Word, Markdown, text or JSON, up to 10 MB."
          >
            {(control) => (
              <Input
                {...control}
                name="file"
                type="file"
                accept=".pdf,.docx,.md,.markdown,.txt,.json"
                className="py-1.5"
              />
            )}
          </Field>
          <Field label="Or paste the text">
            {(control) => (
              <Textarea {...control} name="text" className="min-h-24" />
            )}
          </Field>
          <Field
            label="Name (optional)"
            hint="Use the same name again to compare a new version."
          >
            {(control) => <Input {...control} name="name" maxLength={500} />}
          </Field>
          {add.error && <Notice tone="error">{add.error.message}</Notice>}
          {result && (
            <Notice tone={result.warning ? "warning" : "info"}>
              {result.added + result.changed + result.unchanged === 0
                ? "No rules were found. Sentences with words such as must, cannot or only count as rules."
                : `${result.added} new, ${result.changed} changed, ${result.unchanged} unchanged.`}
              {result.outdated > 0 &&
                ` ${plural(result.outdated, "requirement")} no longer in it.`}
              {result.warning && ` ${result.warning}.`}
            </Notice>
          )}
          <Button
            needs="write"
            type="submit"
            tone="solid"
            pending={add.isPending}
          >
            Add document
          </Button>
        </form>
      </Panel>
      {counts.size > 0 && (
        <Panel>
          <PanelHeader title="Documents" />
          <ul>
            {[...counts].map(([source, count]) => (
              <li
                key={source}
                className="flex items-center justify-between gap-3 border-t border-line px-4 py-2 first:border-t-0"
              >
                <span className="min-w-0">
                  <span className="block truncate">{source}</span>
                  <span className="text-sm text-ink-3">
                    {plural(count, "requirement")}
                  </span>
                </span>
                <Button
                  needs="write"
                  tone="ghost"
                  size="icon"
                  aria-label={`Delete ${source}`}
                  onClick={() => setRemoving(source)}
                >
                  <Trash2 aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Delete ${removing}?`}
        description="The requirements taken from it are deleted too. Tests stay."
        action="Delete document"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </div>
  );
}
