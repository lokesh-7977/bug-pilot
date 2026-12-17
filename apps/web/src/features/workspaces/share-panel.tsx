import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import type { Project } from "~/features/projects/queries";
import { api, unwrap } from "~/shared/api/client";
import { can } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
import { Field, Select } from "~/shared/ui/field";
import { Notice, Panel, PanelHeader } from "~/shared/ui/layout";
import { toast } from "~/shared/ui/toast";
import { refreshAccess, workspacesQuery } from "./queries";

/** Workspaces into which this person may put projects. */
export function useTargets() {
  const { data } = useQuery(workspacesQuery);
  return (data ?? []).filter((item) => can(item.role, "configure"));
}

export function SharePanel({ project }: { project: Project }) {
  const client = useQueryClient();
  const targets = useTargets();
  const current = project.workspace_id ?? "";
  const [chosen, setChosen] = useState(current);
  const move = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/projects/{project_id}/workspace", {
          params: { path: { project_id: project.id } },
          body: { workspace_id: chosen || null },
        }),
      ),
    onSuccess: async (moved) => {
      toast(
        moved.workspace_name
          ? `Shared in ${moved.workspace_name}`
          : "Only you can open this project now",
      );
      await refreshAccess(client);
    },
  });
  return (
    <Panel>
      <PanelHeader title="Who can open this project" />
      <form
        className="grid gap-4 p-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          move.mutate();
        }}
      >
        <Field
          label="Workspace"
          hint="All members of the workspace can open the project. Their role decides what they may change."
        >
          {(control) => (
            <Select
              {...control}
              value={chosen}
              onChange={(event) => setChosen(event.target.value)}
            >
              <option value="">Only me</option>
              {current && !targets.some((item) => item.id === current) && (
                <option value={current}>{project.workspace_name}</option>
              )}
              {targets.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {move.error && <Notice tone="error">{move.error.message}</Notice>}
        <Button
          type="submit"
          needs="manage"
          className="justify-self-start"
          pending={move.isPending}
          disabled={chosen === current}
        >
          Save
        </Button>
      </form>
    </Panel>
  );
}
