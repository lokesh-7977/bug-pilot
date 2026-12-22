import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Users } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Field, Input } from "~/shared/ui/field";
import {
  EmptyState,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
  Table,
  Td,
  Th,
} from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { toast, toastError } from "~/shared/ui/toast";
import { usersQuery } from "./queries";
import { ShownOnce } from "./shown-once";

type User = Schemas["UserView"];

const accessOf = (user: User) =>
  !user.active
    ? (["cancelled", "Removed"] as const)
    : user.has_password
      ? (["passed", "Can sign in"] as const)
      : (["not_run", "Has not chosen a password yet"] as const);

export function UsersPanel() {
  const client = useQueryClient();
  const users = useQuery(usersQuery);
  // Null adds somebody. A person gets a new link, and may need an email address first.
  const [editing, setEditing] = useState<User | null | undefined>();
  const [removing, setRemoving] = useState<User | null>(null);
  const refresh = () =>
    client.invalidateQueries({ queryKey: usersQuery.queryKey });

  const link = useMutation({
    mutationFn: (values: FormData) => {
      const email = String(values.get("email")).trim();
      return editing
        ? unwrap(
            api.POST("/users/{user_id}/password-link", {
              params: { path: { user_id: editing.id } },
              body: { email },
            }),
          )
        : unwrap(
            api.POST("/users", {
              body: { name: String(values.get("name")).trim(), email },
            }),
          );
    },
    onSuccess: async () => {
      setEditing(undefined);
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (user: User) =>
      unwrap(
        api.DELETE("/users/{user_id}", {
          params: { path: { user_id: user.id } },
        }),
      ),
    onSuccess: async (_, user) => {
      setRemoving(null);
      toast(`${user.name} can no longer sign in`);
      await refresh();
    },
    onError: toastError,
  });
  const open = (user: User | null) => {
    link.reset();
    setEditing(user);
  };

  return (
    <Panel className="max-w-4xl">
      <PanelHeader
        title="People"
        description="Everyone else who can sign in. They see their own projects and those of their workspaces."
      >
        <Button onClick={() => open(null)}>
          <Plus aria-hidden />
          Add person
        </Button>
      </PanelHeader>
      {users.isPending ? (
        <Skeleton className="m-4 h-24" />
      ) : users.error ? (
        <Notice tone="error" className="m-4">
          {users.error.message}
        </Notice>
      ) : users.data.length === 0 ? (
        <EmptyState icon={Users} title="Only you so far">
          Add someone, then send them the link to choose a password.
        </EmptyState>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Email address</Th>
              <Th>Access</Th>
              <Th>
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {users.data.map((user) => {
              const [status, access] = accessOf(user);
              return (
                <tr key={user.id}>
                  <Td className="font-medium">{user.name}</Td>
                  <Td className="text-ink-2 [overflow-wrap:anywhere]">
                    {user.email ?? "None"}
                  </Td>
                  <Td>
                    <span className="inline-flex items-center gap-1.5">
                      <StatusIcon status={status} />
                      {access}
                    </span>
                  </Td>
                  <Td className="py-1.5">
                    {user.active && (
                      <div className="flex justify-end gap-1">
                        <Button
                          size="sm"
                          tone="ghost"
                          onClick={() => open(user)}
                        >
                          New password link
                        </Button>
                        <Button
                          size="sm"
                          tone="ghost"
                          onClick={() => setRemoving(user)}
                        >
                          Remove
                        </Button>
                      </div>
                    )}
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}

      <Dialog
        open={editing !== undefined}
        onOpenChange={() => setEditing(undefined)}
        title={editing ? `New link for ${editing.name}` : "Add a person"}
        description={
          editing
            ? "They choose a new password with it. The current one works until then."
            : "You get a link to send them. They choose their own password with it."
        }
      >
        <form
          className="grid gap-4"
          onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            link.mutate(new FormData(event.currentTarget));
          }}
        >
          {!editing && (
            <Field label="Name">
              {(control) => (
                <Input {...control} name="name" required maxLength={100} />
              )}
            </Field>
          )}
          <Field label="Email address">
            {(control) => (
              <Input
                {...control}
                name="email"
                type="email"
                required
                maxLength={254}
                autoComplete="off"
                defaultValue={editing?.email ?? ""}
              />
            )}
          </Field>
          {link.error && <Notice tone="error">{link.error.message}</Notice>}
          <DialogActions>
            <Button onClick={() => setEditing(undefined)}>Cancel</Button>
            <Button type="submit" tone="solid" pending={link.isPending}>
              {editing ? "Make link" : "Add person"}
            </Button>
          </DialogActions>
        </form>
      </Dialog>
      <ShownOnce
        value={
          link.data &&
          `${window.location.origin}/set-password#${link.data.code}`
        }
        title={`Link for ${link.data?.name ?? ""}`}
        description="BugPilot sends no email, so send it to them yourself. It works once, for three days."
        onClose={() => link.reset()}
      />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Remove ${removing?.name ?? ""}?`}
        description="They are signed out at once. Their projects and runs are kept."
        action="Remove person"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </Panel>
  );
}
