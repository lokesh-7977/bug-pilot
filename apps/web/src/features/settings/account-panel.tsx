import {
  useMutation,
  useQuery,
  useQueryClient,
  useSuspenseQuery,
} from "@tanstack/react-query";
import { KeyRound, Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { PasswordInput, SHORTEST_PASSWORD } from "~/features/auth/account-form";
import { meQuery } from "~/features/auth/queries";
import { api, unwrap } from "~/shared/api/client";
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
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";
import { toolTokensQuery } from "./queries";
import { ShownOnce } from "./shown-once";

export function AccountPanel() {
  return (
    <div className="grid max-w-3xl gap-6">
      <Profile />
      <Password />
      <ToolTokens />
    </div>
  );
}

function Profile() {
  const client = useQueryClient();
  const { data: me } = useSuspenseQuery(meQuery);
  const save = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.PATCH("/me", {
          body: {
            name: String(values.get("name")).trim(),
            email: String(values.get("email")).trim(),
            password: String(values.get("password")),
          },
        }),
      ),
    onSuccess: (result) => {
      client.setQueryData(meQuery.queryKey, result);
      toast("Account saved");
    },
  });
  return (
    <Panel>
      <PanelHeader title="Your account" description="You sign in with it." />
      <form
        key={`${me.name} ${me.email}`}
        className="grid gap-4 p-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name">
            {(control) => (
              <Input
                {...control}
                name="name"
                required
                maxLength={100}
                autoComplete="name"
                defaultValue={me.name}
              />
            )}
          </Field>
          <Field label="Email address">
            {(control) => (
              <Input
                {...control}
                name="email"
                type="email"
                required
                maxLength={254}
                autoComplete="username"
                defaultValue={me.email ?? ""}
              />
            )}
          </Field>
          <Field label="Current password" hint="To confirm that it is you.">
            {(control) => (
              <PasswordInput
                {...control}
                name="password"
                autoComplete="current-password"
              />
            )}
          </Field>
        </div>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <Button
          type="submit"
          className="justify-self-start"
          pending={save.isPending}
        >
          Save account
        </Button>
      </form>
    </Panel>
  );
}

function Password() {
  const change = useMutation({
    mutationFn: ({ values }: { values: FormData; form: HTMLFormElement }) =>
      unwrap(
        api.POST("/me/password", {
          body: {
            current: String(values.get("current")),
            password: String(values.get("password")),
          },
        }),
      ),
    onSuccess: (_, { form }) => {
      form.reset();
      toast("Password changed");
    },
  });
  return (
    <Panel>
      <PanelHeader
        title="Password"
        description="Everywhere else you are signed in, you have to sign in again."
      />
      <form
        className="grid gap-4 p-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          const form = event.currentTarget;
          change.mutate({ values: new FormData(form), form });
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Current password">
            {(control) => (
              <PasswordInput
                {...control}
                name="current"
                autoComplete="current-password"
              />
            )}
          </Field>
          <Field
            label="New password"
            hint={`At least ${SHORTEST_PASSWORD} characters.`}
          >
            {(control) => (
              <PasswordInput
                {...control}
                name="password"
                minLength={SHORTEST_PASSWORD}
                autoComplete="new-password"
              />
            )}
          </Field>
        </div>
        {change.error && <Notice tone="error">{change.error.message}</Notice>}
        <Button
          type="submit"
          className="justify-self-start"
          pending={change.isPending}
        >
          Change password
        </Button>
      </form>
    </Panel>
  );
}

function ToolTokens() {
  const client = useQueryClient();
  const tokens = useQuery(toolTokensQuery);
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<{ id: string; name: string }>();
  const refresh = () =>
    client.invalidateQueries({ queryKey: toolTokensQuery.queryKey });
  const add = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.POST("/me/tokens", {
          body: {
            name: String(values.get("name")).trim(),
            expires_in_days: Number(values.get("days")),
          },
        }),
      ),
    onSuccess: async () => {
      setAdding(false);
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/me/tokens/{token_id}", {
          params: { path: { token_id: id } },
        }),
      ),
    onSuccess: async () => {
      setRemoving(undefined);
      toast("The token no longer works");
      await refresh();
    },
    onError: toastError,
  });

  return (
    <Panel>
      <PanelHeader
        title="Tokens for tools"
        description="Only for the command line, CI and coding agents, which cannot type a password."
      >
        <Button
          onClick={() => {
            add.reset();
            setAdding(true);
          }}
        >
          <Plus aria-hidden />
          New token
        </Button>
      </PanelHeader>
      {tokens.isPending ? (
        <Skeleton className="m-4 h-16" />
      ) : tokens.error ? (
        <Notice tone="error" className="m-4">
          {tokens.error.message}
        </Notice>
      ) : tokens.data.length === 0 ? (
        <EmptyState icon={KeyRound} title="No tokens">
          You do not need one to use this dashboard.
        </EmptyState>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Used by</Th>
              <Th>Created</Th>
              <Th>Expires</Th>
              <Th>
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {tokens.data.map((token) => (
              <tr key={token.id}>
                <Td className="font-medium">{token.name}</Td>
                <Td className="text-ink-2">
                  <Time value={token.created_at} />
                </Td>
                <Td className="text-ink-2">
                  {token.expires_at ? (
                    <Time value={token.expires_at} />
                  ) : (
                    "Never"
                  )}
                </Td>
                <Td className="py-1.5 text-right">
                  <Button
                    size="sm"
                    tone="ghost"
                    onClick={() => setRemoving(token)}
                  >
                    Delete
                  </Button>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}

      <Dialog
        open={adding}
        onOpenChange={setAdding}
        title="New token for a tool"
        description="The tool can do with projects what you can do. It cannot change accounts or keys."
      >
        <form
          className="grid gap-4"
          onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            add.mutate(new FormData(event.currentTarget));
          }}
        >
          <Field label="What will use it?">
            {(control) => (
              <Input
                {...control}
                name="name"
                required
                maxLength={100}
                placeholder="GitHub Actions"
              />
            )}
          </Field>
          <Field label="Works for (days)">
            {(control) => (
              <Input
                {...control}
                name="days"
                type="number"
                min={1}
                max={365}
                required
                defaultValue={90}
              />
            )}
          </Field>
          {add.error && <Notice tone="error">{add.error.message}</Notice>}
          <DialogActions>
            <Button onClick={() => setAdding(false)}>Cancel</Button>
            <Button type="submit" tone="solid" pending={add.isPending}>
              Create token
            </Button>
          </DialogActions>
        </form>
      </Dialog>
      <ShownOnce
        value={add.data?.token}
        title={`Token for ${add.data?.name ?? ""}`}
        description="Copy it now. It cannot be shown again."
        // The mutation keeps its last result, and the token must not stay in memory.
        onClose={() => add.reset()}
      />
      <ConfirmDialog
        open={removing !== undefined}
        onOpenChange={() => setRemoving(undefined)}
        title={`Delete the token for ${removing?.name ?? ""}?`}
        description="Whatever uses it stops working at once."
        action="Delete token"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </Panel>
  );
}
