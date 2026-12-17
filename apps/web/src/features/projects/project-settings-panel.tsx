import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { refreshRuns } from "~/features/runs/queries";
import { SharePanel } from "~/features/workspaces/share-panel";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Field, Input } from "~/shared/ui/field";
import { Notice, Panel, PanelHeader } from "~/shared/ui/layout";
import { toast, toastError } from "~/shared/ui/toast";
import { type Project, projectsQuery } from "./queries";

export function ProjectSettingsPanel({ project }: { project: Project }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState(project.name);
  const [deleting, setDeleting] = useState(false);
  const params = { path: { project_id: project.id } };

  const rename = useMutation({
    mutationFn: () =>
      unwrap(
        api.PATCH("/projects/{project_id}", {
          params,
          body: { name: name.trim() },
        }),
      ),
    onSuccess: async () => {
      toast("Name saved");
      await client.invalidateQueries({ queryKey: projectsQuery.queryKey });
    },
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/projects/{project_id}", { params })),
    onSuccess: async (result) => {
      const { runs } = result as { runs: number };
      await navigate({ to: "/projects" });
      client.removeQueries({ queryKey: ["projects", project.id] });
      await Promise.all([
        client.invalidateQueries({ queryKey: projectsQuery.queryKey }),
        refreshRuns(client),
      ]);
      toast(`Deleted ${project.name} and ${plural(runs, "run")}`);
    },
    onError: (error) => {
      setDeleting(false);
      toastError(error);
    },
  });

  return (
    <div className="grid max-w-2xl gap-6">
      <Panel>
        <PanelHeader title="Name" />
        <form
          className="grid gap-4 p-4"
          onSubmit={(event) => {
            event.preventDefault();
            rename.mutate();
          }}
        >
          <Field
            label="Project name"
            hint="The address cannot change, because past results belong to it."
          >
            {(control) => (
              <Input
                {...control}
                value={name}
                required
                maxLength={100}
                onChange={(event) => setName(event.target.value)}
              />
            )}
          </Field>
          {rename.error && <Notice tone="error">{rename.error.message}</Notice>}
          <Button
            needs="configure"
            type="submit"
            className="justify-self-start"
            pending={rename.isPending}
            disabled={!name.trim() || name.trim() === project.name}
          >
            Save name
          </Button>
        </form>
      </Panel>
      <SharePanel key={project.workspace_id} project={project} />
      <Panel>
        <PanelHeader title="Delete this project" />
        <div className="grid gap-4 p-4">
          <p className="text-ink-2">
            Removes the project with all of its runs, findings, screenshots,
            documents and saved logins. This cannot be undone.
          </p>
          <Button
            needs="manage"
            tone="danger"
            className="justify-self-start"
            onClick={() => setDeleting(true)}
          >
            Delete project
          </Button>
        </div>
      </Panel>
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${project.name}?`}
        description="All of its runs, findings, screenshots, documents and saved logins are removed for good."
        action="Delete project"
        typeToConfirm={project.name}
        pending={remove.isPending}
        onConfirm={() => remove.mutate()}
      />
    </div>
  );
}
