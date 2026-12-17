import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import type { FormEvent } from "react";
import { type Project, projectsQuery } from "~/features/projects/queries";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { hostOf } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Choice, Field, Input } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { CHECK_KEYS } from "./checks";
import { refreshRuns } from "./queries";

const PAGES = 8;

/** “example.com” is an address too. Computers on the local network rarely have a certificate. */
export function readAddress(text: string) {
  const value = text.trim();
  const local = /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/i;
  const full = /^https?:\/\//i.test(value)
    ? value
    : `${local.test(value) ? "http" : "https"}://${value}`;
  if (!URL.canParse(full) || /\s/.test(value) || !value)
    throw new Error("Enter an address, such as https://example.com");
  return new URL(full).href;
}

/** Starts with nothing but an address. The project is made on the way. */
export function QuickScanForm({
  project,
  signIn,
}: {
  project?: Project;
  /** Logins can be stored on this installation. */
  signIn: boolean;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const start = useMutation({
    mutationFn: async ({ address, ask }: { address: string; ask: boolean }) => {
      let target = project;
      if (!target) {
        const url = readAddress(address);
        const known = await client.fetchQuery(projectsQuery);
        target =
          known.find((item) => new URL(item.url).href === url) ??
          (await unwrap(
            api.POST("/projects", {
              body: { name: hostOf(url), url, workspace_id: null },
            }),
          ));
        await client.invalidateQueries({ queryKey: projectsQuery.queryKey });
      }
      return unwrap(
        api.POST("/runs", {
          body: {
            project_id: target.id,
            objective: "Quick website scan",
            ask_sign_in: ask,
            authorize_synthetic_submissions: false,
            audits: CHECK_KEYS,
            explore_controls: true,
            concurrency: 2,
            budget: {
              max_seconds: 300,
              max_pages: PAGES,
              max_tools: 80 + PAGES * 25,
            } as Schemas["Budget"],
            seed: 42,
          },
        }),
      );
    },
    onSuccess: async (run) => {
      void refreshRuns(client);
      await navigate({ to: "/runs/$runId", params: { runId: run.id } });
    },
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        start.mutate({
          address: String(values.get("address") ?? ""),
          ask: values.get("ask") === "on",
        });
      }}
    >
      {!project && (
        <Field
          label="Address"
          hint="A site you own or may test. It can also run on this computer."
        >
          {(control) => (
            <Input
              {...control}
              name="address"
              inputMode="url"
              autoComplete="url"
              required
              placeholder="https://example.com"
              className="h-11"
            />
          )}
        </Field>
      )}
      {signIn && (
        <Choice
          kind="checkbox"
          name="ask"
          defaultChecked
          label="Ask me to sign in when the site needs it"
          hint="You sign in yourself in the live browser. The run waits up to 5 minutes, so stay on its page."
        />
      )}
      {start.error && <Notice tone="error">{start.error.message}</Notice>}
      <Button
        type="submit"
        tone="solid"
        size="lg"
        className="justify-self-start"
        pending={start.isPending || start.isSuccess}
      >
        Start scan
      </Button>
      <p className="text-sm text-ink-3">
        Up to {PAGES} pages and 5 minutes. Choose Custom for more.
      </p>
    </form>
  );
}
