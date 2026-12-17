import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Server, Trash2, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { humanize } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Input, Select } from "~/shared/ui/field";
import { EmptyState, Notice, Panel, Skeleton } from "~/shared/ui/layout";
import { toastError } from "~/shared/ui/toast";
import { HooksField, hooksOf } from "./hooks-field";
import { type LoginDraft, LoginsField, toLogins } from "./logins-field";
import { type Environment, environmentsQuery } from "./queries";

const PLACES: Environment["kind"][] = [
  "local",
  "development",
  "staging",
  "production",
];

export function EnvironmentsPanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const environments = useQuery(environmentsQuery(projectId));
  const [editing, setEditing] = useState<Environment | "new" | null>(null);
  const [removing, setRemoving] = useState<Environment | null>(null);
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/environments/{environment_id}", {
          params: { path: { environment_id: id } },
        }),
      ),
    onSuccess: () => setRemoving(null),
    onError: toastError,
    onSettled: () =>
      client.invalidateQueries({
        queryKey: environmentsQuery(projectId).queryKey,
      }),
  });
  if (environments.isPending) return <Skeleton className="h-48" />;
  if (environments.error)
    return <Notice tone="error">{environments.error.message}</Notice>;
  const add = (
    <Button needs="configure" tone="solid" onClick={() => setEditing("new")}>
      <Plus aria-hidden />
      New environment
    </Button>
  );

  return (
    <div className="grid gap-4">
      {environments.data.length > 0 && (
        <div className="justify-self-end">{add}</div>
      )}
      <Panel>
        {environments.data.length === 0 ? (
          <EmptyState icon={Server} title="No environments yet" action={add}>
            Saved tests run at the project address. Add an environment to run
            them somewhere else, or to give them values such as an API key.
          </EmptyState>
        ) : (
          <ul>
            {environments.data.map((item) => (
              <li
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-4 border-t border-line px-4 py-3 first:border-t-0"
              >
                <div className="min-w-0">
                  <h2 className="font-medium">{item.name}</h2>
                  <p className="font-mono text-sm [overflow-wrap:anywhere]">
                    {item.base_url}
                  </p>
                  <p className="text-sm text-ink-3">
                    {humanize(item.kind)},{" "}
                    {item.allow_writes
                      ? "tests may change data"
                      : "tests may only read"}
                    {item.restricted && ", only administrators start runs"}
                    {item.secret_names.length > 0 &&
                      `, secrets: ${item.secret_names.join(", ")}`}
                    {item.logins.length > 0 &&
                      `, logins: ${item.logins.map((login) => login.name).join(", ")}`}
                    {item.inbox.kind !== "none" && ", reads a test mailbox"}
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button
                    needs="configure"
                    tone="ghost"
                    size="icon"
                    aria-label={`Delete ${item.name}`}
                    onClick={() => setRemoving(item)}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                  <Button
                    needs="configure"
                    tone="ghost"
                    size="icon"
                    aria-label={`Edit ${item.name}`}
                    onClick={() => setEditing(item)}
                  >
                    <Pencil aria-hidden />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {editing && (
        <EnvironmentDialog
          projectId={projectId}
          environment={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Delete ${removing?.name}?`}
        description="Its variables and secrets are removed. Earlier results stay."
        action="Delete environment"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </div>
  );
}

type Pair = { id: number; name: string; value: string; saved?: boolean };
let nextId = 0;
const pair = (name = "", value = "", saved = false): Pair => ({
  id: nextId++,
  name,
  value,
  saved,
});

function EnvironmentDialog({
  projectId,
  environment,
  onClose,
}: {
  projectId: string;
  environment?: Environment;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const [variables, setVariables] = useState(() =>
    Object.entries(environment?.variables ?? {}).map(([k, v]) => pair(k, v)),
  );
  const [secrets, setSecrets] = useState(() =>
    (environment?.secret_names ?? []).map((name) => pair(name, "", true)),
  );
  const [logins, setLogins] = useState<LoginDraft[]>(() =>
    (environment?.logins ?? []).map((item) => ({ ...item, id: nextId++ })),
  );
  const [hooks, setHooks] = useState(() => hooksOf(environment?.hooks));
  const [mailbox, setMailbox] = useState(environment?.inbox.kind ?? "none");
  const save = useMutation({
    mutationFn: (values: FormData) => {
      const named = (items: Pair[]) => items.filter((item) => item.name.trim());
      const body = {
        name: String(values.get("name")).trim(),
        kind: String(values.get("kind")) as Environment["kind"],
        base_url: String(values.get("base_url")).trim(),
        api_url: String(values.get("api_url")).trim() || null,
        allow_writes: values.get("allow_writes") === "on",
        restricted: values.get("restricted") === "on",
        variables: Object.fromEntries(
          named(variables).map((item) => [item.name.trim(), item.value]),
        ),
        // Null keeps the value that is already saved.
        secrets: Object.fromEntries(
          named(secrets).map((item) => [
            item.name.trim(),
            item.saved && !item.value ? null : item.value,
          ]),
        ),
        logins: toLogins(logins),
        hooks,
        inbox: {
          kind: mailbox,
          url: String(values.get("mailbox_url") ?? "").trim(),
          timeout_seconds: Number(values.get("mailbox_seconds") ?? 30),
        },
      };
      return environment
        ? unwrap(
            api.PUT("/environments/{environment_id}", {
              params: { path: { environment_id: environment.id } },
              body,
            }),
          )
        : unwrap(
            api.POST("/projects/{project_id}/environments", {
              params: { path: { project_id: projectId } },
              body,
            }),
          );
    },
    onSuccess: async () => {
      await client.invalidateQueries({
        queryKey: environmentsQuery(projectId).queryKey,
      });
      onClose();
    },
  });

  return (
    <Dialog
      open
      onOpenChange={onClose}
      title={environment ? "Edit environment" : "New environment"}
    >
      <form
        className="grid gap-4"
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
                maxLength={60}
                defaultValue={environment?.name}
                placeholder="Staging"
              />
            )}
          </Field>
          <Field label="Kind">
            {(control) => (
              <Select
                {...control}
                name="kind"
                defaultValue={environment?.kind ?? "staging"}
              >
                {PLACES.map((value) => (
                  <option key={value} value={value}>
                    {humanize(value)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        <Field label="Site address">
          {(control) => (
            <Input
              {...control}
              name="base_url"
              type="url"
              required
              defaultValue={environment?.base_url}
              placeholder="https://staging.example.com"
            />
          )}
        </Field>
        <Field
          label="API address (optional)"
          hint="Only when the API has its own address."
        >
          {(control) => (
            <Input
              {...control}
              name="api_url"
              type="url"
              defaultValue={environment?.api_url ?? ""}
              placeholder="https://api.staging.example.com"
            />
          )}
        </Field>
        <Pairs
          title="Variables"
          hint="Use a value in a test by writing {{name}}."
          items={variables}
          onChange={setVariables}
        />
        <Pairs
          title="Secrets"
          hint="Stored encrypted, and removed from results. The one named authorization is sent as the login of API requests."
          items={secrets}
          onChange={setSecrets}
          secret
        />
        <Choice
          kind="checkbox"
          name="allow_writes"
          defaultChecked={environment?.allow_writes ?? false}
          label="Tests may change data here"
          hint="Leave this off for production."
        />
        <Choice
          kind="checkbox"
          name="restricted"
          defaultChecked={environment?.restricted ?? false}
          label="Only administrators may start runs here"
          hint="Matters for projects that are shared in a workspace. Schedules keep running."
        />
        <LoginsField
          projectId={projectId}
          secrets={secrets.map((item) => item.name.trim()).filter(Boolean)}
          items={logins}
          onChange={setLogins}
        />
        <fieldset className="grid gap-3">
          <legend className="mb-1.5 font-medium">One-time codes</legend>
          <Field
            label="Where codes arrive"
            hint={
              mailbox === "none"
                ? "Tests can ask a person for a code, or work it out from the secret of an authenticator app."
                : "If the mailbox needs a login, add a secret named mailbox_authorization."
            }
          >
            {(control) => (
              <Select
                {...control}
                value={mailbox}
                onChange={(event) =>
                  setMailbox(event.target.value as typeof mailbox)
                }
              >
                <option value="none">No mailbox</option>
                <option value="mailpit">Mailpit test mailbox</option>
              </Select>
            )}
          </Field>
          {mailbox !== "none" && (
            <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_8rem]">
              <Field label="Mailbox address">
                {(control) => (
                  <Input
                    {...control}
                    name="mailbox_url"
                    type="url"
                    required
                    defaultValue={environment?.inbox.url}
                    placeholder="https://mail.staging.example.com"
                  />
                )}
              </Field>
              <Field label="Wait (seconds)">
                {(control) => (
                  <Input
                    {...control}
                    name="mailbox_seconds"
                    type="number"
                    min={1}
                    max={120}
                    required
                    defaultValue={environment?.inbox.timeout_seconds ?? 30}
                  />
                )}
              </Field>
            </div>
          )}
        </fieldset>
        <HooksField
          projectId={projectId}
          value={hooks}
          onChange={setHooks}
          hint="Once for each run here, around all of its tests."
        />
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={save.isPending}>
            Save environment
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

function Pairs({
  title,
  hint,
  items,
  onChange,
  secret = false,
}: {
  title: string;
  hint: string;
  items: Pair[];
  onChange: (items: Pair[]) => void;
  secret?: boolean;
}) {
  const set = (id: number, change: Partial<Pair>) =>
    onChange(
      items.map((item) => (item.id === id ? { ...item, ...change } : item)),
    );
  const one = title.slice(0, -1).toLowerCase();
  return (
    <fieldset className="grid gap-2">
      <legend className="font-medium">{title}</legend>
      <p className="text-sm text-ink-3">{hint}</p>
      {items.map((item) => (
        <div key={item.id} className="flex gap-2">
          <Input
            aria-label={`Name of ${one}`}
            placeholder="name"
            className="font-mono"
            value={item.name}
            readOnly={item.saved}
            onChange={(event) => set(item.id, { name: event.target.value })}
          />
          <Input
            aria-label={`Value of ${item.name || one}`}
            placeholder={item.saved ? "Saved. Type to replace" : "value"}
            type={secret ? "password" : "text"}
            autoComplete="off"
            value={item.value}
            onChange={(event) => set(item.id, { value: event.target.value })}
          />
          <Button
            tone="ghost"
            size="icon"
            aria-label={`Remove ${item.name || one}`}
            onClick={() => onChange(items.filter((i) => i.id !== item.id))}
          >
            <X aria-hidden />
          </Button>
        </div>
      ))}
      <Button
        size="sm"
        className="justify-self-start"
        onClick={() => onChange([...items, pair()])}
      >
        <Plus aria-hidden />
        Add {one}
      </Button>
    </fieldset>
  );
}
