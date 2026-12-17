import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Users } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { CopyButton } from "~/shared/ui/copy-button";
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
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";
import { usersQuery } from "./queries";

type User = Schemas["UserView"];
type Issued = { name: string; token: string };
const DAYS = 90;

export function UsersPanel() {
  const client = useQueryClient();
  const users = useQuery(usersQuery);
  const [adding, setAdding] = useState(false);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [replacing, setReplacing] = useState<User | null>(null);
  const [removing, setRemoving] = useState<User | null>(null);
  const refresh = () =>
    client.invalidateQueries({ queryKey: usersQuery.queryKey });

  const add = useMutation({
    mutationFn: async (body: { name: string; expires_in_days: number }) =>
      (await unwrap(api.POST("/users", { body }))) as Issued,
    onSuccess: async (result) => {
      setAdding(false);
      setIssued(result);
      await refresh();
    },
  });
  const replace = useMutation({
    mutationFn: async (user: User) => {
      const result = (await unwrap(
        api.POST("/users/{user_id}/token", {
          params: { path: { user_id: user.id } },
          body: { expires_in_days: DAYS },
        }),
      )) as { token: string };
      return { name: user.name, token: result.token };
    },
    onSuccess: async (result) => {
      setReplacing(null);
      setIssued(result);
      await refresh();
    },
    onError: toastError,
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

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    add.mutate({
      name: String(values.get("name")).trim(),
      expires_in_days: Number(values.get("days")),
    });
  };

  return (
    <Panel className="max-w-4xl">
      <PanelHeader
        title="People"
        description="Everyone who can sign in. They see their own projects and those of their workspaces."
      >
        <Button
          onClick={() => {
            add.reset();
            setAdding(true);
          }}
        >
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
          Add someone to give them their own access token.
        </EmptyState>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Access</Th>
              <Th>Token expires</Th>
              <Th>
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {users.data.map((user) => (
              <tr key={user.id}>
                <Td className="font-medium">{user.name}</Td>
                <Td>
                  <span className="inline-flex items-center gap-1.5">
                    <StatusIcon status={user.active ? "passed" : "cancelled"} />
                    {user.active ? "Can sign in" : "Removed"}
                  </span>
                </Td>
                <Td className="text-ink-2">
                  {!user.active ? (
                    "None"
                  ) : user.token_expires_at ? (
                    <Time value={user.token_expires_at} />
                  ) : (
                    "Never"
                  )}
                </Td>
                <Td className="py-1.5">
                  {user.active && (
                    <div className="flex justify-end gap-1">
                      <Button
                        size="sm"
                        tone="ghost"
                        onClick={() => setReplacing(user)}
                      >
                        Replace token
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
            ))}
          </tbody>
        </Table>
      )}

      <Dialog
        open={adding}
        onOpenChange={setAdding}
        title="Add a person"
        description="They sign in with a token that is shown to you once."
      >
        <form onSubmit={submit} className="grid gap-4">
          <Field label="Name">
            {(control) => (
              <Input {...control} name="name" required maxLength={100} />
            )}
          </Field>
          <Field label="Token works for (days)">
            {(control) => (
              <Input
                {...control}
                name="days"
                type="number"
                min={1}
                max={365}
                required
                defaultValue={DAYS}
              />
            )}
          </Field>
          {add.error && <Notice tone="error">{add.error.message}</Notice>}
          <DialogActions>
            <Button onClick={() => setAdding(false)}>Cancel</Button>
            <Button type="submit" tone="solid" pending={add.isPending}>
              Add person
            </Button>
          </DialogActions>
        </form>
      </Dialog>

      <Dialog
        open={issued !== null}
        onOpenChange={() => {
          setIssued(null);
          // The mutations keep their last result; the token must not stay in memory.
          add.reset();
          replace.reset();
        }}
        title={`Token for ${issued?.name ?? ""}`}
        description="Copy it now and hand it over privately. It cannot be shown again."
      >
        <div className="grid gap-4">
          <code className="select-all rounded-md bg-tint p-3 font-mono text-sm [overflow-wrap:anywhere]">
            {issued?.token}
          </code>
          <DialogActions>
            <CopyButton value={issued?.token ?? ""} label="Copy token" />
          </DialogActions>
        </div>
      </Dialog>

      <ConfirmDialog
        open={replacing !== null}
        onOpenChange={() => setReplacing(null)}
        title={`Replace the token of ${replacing?.name ?? ""}?`}
        description={`Their current token stops working at once. The new one works for ${DAYS} days.`}
        action="Replace token"
        pending={replace.isPending}
        onConfirm={() => replacing && replace.mutate(replacing)}
      />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Remove ${removing?.name ?? ""}?`}
        description="Their token stops working at once. Their projects and runs are kept."
        action="Remove person"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </Panel>
  );
}
