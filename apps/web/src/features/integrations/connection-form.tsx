import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { PasswordInput } from "~/features/auth/account-form";
import { AiCheck } from "~/features/settings/ai-check";
import {
  capabilitiesQuery,
  connectionsQuery,
} from "~/features/settings/queries";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Choice, Field, Input, Select } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";

type All = Schemas["Connections"];
type Saved = Schemas["ConnectionView"];
type Name = "ai" | "github" | "qdrant";
type AiInput = Schemas["AiInput"];

export const PROVIDERS: Record<
  AiInput["ai_provider"],
  { name: string; model: string }
> = {
  anthropic: { name: "Anthropic", model: "claude-opus-5-6" },
  gemini: { name: "Gemini", model: "gemini-3.5-flash-lite" },
  openai: { name: "OpenAI", model: "name of the model" },
  ollama: { name: "Ollama, on this computer", model: "name of the model" },
};

function KeyField({ saved, label }: { saved?: Saved | null; label: string }) {
  const kept = saved?.hint && !saved.unreadable;
  return (
    <Field
      label={label}
      hint={
        kept
          ? `Saved, ends with ${saved.hint}. Leave this empty to keep it.`
          : "Stored encrypted. Nobody can read it here again."
      }
    >
      {(control) => (
        <PasswordInput
          {...control}
          name="key"
          required={!kept}
          minLength={8}
          maxLength={500}
          autoComplete="off"
        />
      )}
    </Field>
  );
}

/** Saves one service, shows who changed it last, and can remove it. */
function ConnectionForm({
  name,
  saved,
  title,
  send,
  children,
  after,
}: {
  name: Name;
  saved?: Saved | null;
  title: string;
  send: (values: FormData, key: string | null) => Promise<All>;
  children: ReactNode;
  after?: ReactNode;
}) {
  const client = useQueryClient();
  const [removing, setRemoving] = useState(false);
  const done = async (result: All) => {
    client.setQueryData(connectionsQuery.queryKey, result);
    await client.invalidateQueries({ queryKey: capabilitiesQuery.queryKey });
  };
  const save = useMutation({
    mutationFn: ({ values }: { values: FormData; form: HTMLFormElement }) =>
      send(values, String(values.get("key") ?? "").trim() || null),
    onSuccess: async (result, { form }) => {
      // The key must not stay in the page.
      const field = form.elements.namedItem("key");
      if (field instanceof HTMLInputElement) field.value = "";
      await done(result);
      toast(`${title} saved`);
    },
  });
  const remove = useMutation({
    mutationFn: () =>
      unwrap(api.DELETE("/connections/{name}", { params: { path: { name } } })),
    onSuccess: async (result) => {
      setRemoving(false);
      await done(result);
      toast(`${title} removed`);
    },
    onError: toastError,
  });
  return (
    <form
      className="grid w-full gap-4"
      onSubmit={(event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const form = event.currentTarget;
        save.mutate({ values: new FormData(form), form });
      }}
    >
      {saved?.unreadable && (
        <Notice tone="warning">
          The saved key was encrypted with another installation key. Enter it
          again.
        </Notice>
      )}
      {children}
      {save.error && <Notice tone="error">{save.error.message}</Notice>}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" tone="solid" pending={save.isPending}>
          Save
        </Button>
        {saved && (
          <Button tone="ghost" onClick={() => setRemoving(true)}>
            Remove
          </Button>
        )}
        {saved && (
          <span className="text-sm text-ink-3">
            Saved by {saved.updated_by}, <Time value={saved.updated_at} />
          </span>
        )}
      </div>
      {after}
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Remove ${title}?`}
        description="The key is deleted from the database. What needs it stops working."
        action="Remove"
        pending={remove.isPending}
        onConfirm={() => remove.mutate()}
      />
    </form>
  );
}

export function AiForm({ saved }: { saved?: Saved | null }) {
  const options = saved?.options as Partial<AiInput> | undefined;
  const [provider, setProvider] = useState<AiInput["ai_provider"]>(
    options?.ai_provider ?? "anthropic",
  );
  const local = provider === "ollama";
  return (
    <ConnectionForm
      name="ai"
      saved={saved}
      title="AI model"
      send={(values, key) =>
        unwrap(
          api.PUT("/connections/ai", {
            body: {
              ai_provider: provider,
              ai_model: String(values.get("model")).trim(),
              ai_max_token_rate: String(values.get("rate") ?? "") || null,
              ai_base_url: String(values.get("url") ?? "").trim(),
              allow_model_calls: values.get("allow") === "on",
              key,
            },
          }),
        )
      }
      after={saved && <AiCheck key={saved.updated_at} />}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Provider">
          {(control) => (
            <Select
              {...control}
              value={provider}
              onChange={(event) =>
                setProvider(event.target.value as typeof provider)
              }
            >
              {Object.entries(PROVIDERS).map(([key, item]) => (
                <option key={key} value={key}>
                  {item.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Model">
          {(control) => (
            <Input
              {...control}
              name="model"
              required
              maxLength={200}
              spellCheck={false}
              placeholder={PROVIDERS[provider].model}
              defaultValue={options?.ai_model}
            />
          )}
        </Field>
        {!local && <KeyField saved={saved} label="API key" />}
        {!local && (
          <Field
            label="Price for 1 million tokens, in US dollars"
            hint="From the provider's price list: the higher of the input and output price. It keeps the spending limit."
          >
            {(control) => (
              <Input
                {...control}
                name="rate"
                type="number"
                min={0.001}
                step="any"
                required
                defaultValue={options?.ai_max_token_rate ?? ""}
              />
            )}
          </Field>
        )}
        <Field
          label="Server address (optional)"
          hint={
            local
              ? "BugPilot in Docker reaches this computer at http://host.docker.internal:11434/v1"
              : "Only for a proxy or a compatible server."
          }
        >
          {(control) => (
            <Input
              {...control}
              name="url"
              type="url"
              maxLength={2048}
              defaultValue={options?.ai_base_url}
            />
          )}
        </Field>
      </div>
      <Choice
        kind="checkbox"
        name="allow"
        label="BugPilot may send requests to this model"
        hint="They cost money, up to the limit of each run."
        defaultChecked={options?.allow_model_calls ?? true}
      />
    </ConnectionForm>
  );
}

export function GitHubForm({ saved }: { saved?: Saved | null }) {
  return (
    <ConnectionForm
      name="github"
      saved={saved}
      title="GitHub"
      send={(values, key) =>
        unwrap(
          api.PUT("/connections/github", {
            body: { github_repositories: String(values.get("names")), key },
          }),
        )
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label="Repositories"
          hint="As owner/name, separated by commas. BugPilot writes to no other one."
        >
          {(control) => (
            <Input
              {...control}
              name="names"
              required
              maxLength={2000}
              spellCheck={false}
              placeholder="acme/shop"
              defaultValue={
                saved?.options.github_repositories as string | undefined
              }
            />
          )}
        </Field>
        <KeyField saved={saved} label="Access token of GitHub" />
      </div>
    </ConnectionForm>
  );
}

export function QdrantForm({ saved }: { saved?: Saved | null }) {
  return (
    <ConnectionForm
      name="qdrant"
      saved={saved}
      title="Qdrant key"
      send={(_, key) =>
        unwrap(api.PUT("/connections/qdrant", { body: { key } }))
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <KeyField saved={saved} label="API key" />
      </div>
    </ConnectionForm>
  );
}
