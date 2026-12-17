import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Plus, UsersRound } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { ROLES } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Field, Input } from "~/shared/ui/field";
import {
  EmptyState,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
} from "~/shared/ui/layout";
import { refreshAccess, workspacesQuery } from "./queries";
import { WorkspaceDetail } from "./workspace-detail";

export function WorkspacesPanel({
  selected,
  onSelect,
}: {
  selected?: string;
  onSelect: (id: string | undefined) => void | Promise<void>;
}) {
  const client = useQueryClient();
  const workspaces = useQuery(workspacesQuery);
  const [adding, setAdding] = useState(false);
  const create = useMutation({
    mutationFn: (name: string) =>
      unwrap(api.POST("/workspaces", { body: { name } })),
    onSuccess: async (workspace) => {
      await refreshAccess(client);
      setAdding(false);
      onSelect(workspace.id);
    },
  });
  if (workspaces.isPending) return <Skeleton className="h-60 max-w-4xl" />;
  if (workspaces.error)
    return <Notice tone="error">{workspaces.error.message}</Notice>;

  const open = workspaces.data.find((item) => item.id === selected);
  const add = (
    <Button
      onClick={() => {
        create.reset();
        setAdding(true);
      }}
    >
      <Plus aria-hidden />
      New workspace
    </Button>
  );
  return (
    <div className="grid max-w-4xl gap-6">
      <Panel>
        <PanelHeader
          title="Workspaces"
          description="Projects that a team shares. Each member has a role."
        >
          {workspaces.data.length > 0 && add}
        </PanelHeader>
        {workspaces.data.length === 0 ? (
          <EmptyState
            icon={UsersRound}
            title="You work alone so far"
            action={add}
          >
            Create a workspace to share projects with other people.
          </EmptyState>
        ) : (
          <ul>
            {workspaces.data.map((item) => (
              <li
                key={item.id}
                className="border-t border-line first:border-t-0"
              >
                <Link
                  to="."
                  search={{ tab: "workspaces", workspace: item.id }}
                  aria-current={item === open ? "true" : undefined}
                  className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 px-4 py-3 hover:bg-tint/50 aria-[current=true]:bg-tint"
                >
                  <span className="font-medium">{item.name}</span>
                  <span className="text-sm text-ink-2">
                    {plural(item.members, "member")},{" "}
                    {plural(item.projects, "project")}. You are{" "}
                    {ROLES[item.role].name}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {open && (
        <WorkspaceDetail
          key={open.id}
          workspace={open}
          onGone={() => onSelect(undefined)}
        />
      )}
      <Dialog
        open={adding}
        onOpenChange={setAdding}
        title="New workspace"
        description="You become its owner. Move projects into it from their settings."
      >
        <form
          className="grid gap-4"
          onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            const values = new FormData(event.currentTarget);
            create.mutate(String(values.get("name")).trim());
          }}
        >
          <Field label="Name">
            {(control) => (
              <Input
                {...control}
                name="name"
                required
                maxLength={100}
                placeholder="Shop team"
              />
            )}
          </Field>
          {create.error && <Notice tone="error">{create.error.message}</Notice>}
          <DialogActions>
            <Button onClick={() => setAdding(false)}>Cancel</Button>
            <Button type="submit" tone="solid" pending={create.isPending}>
              Create workspace
            </Button>
          </DialogActions>
        </form>
      </Dialog>
    </div>
  );
}
