import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { type Project, savedLoginsQuery } from "~/features/projects/queries";
import { loginName } from "~/features/projects/saved-logins-panel";
import { environmentsQuery } from "~/features/tests/queries";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Choice, Field, Input, Select, Textarea } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { refreshRuns } from "./queries";

export function JourneyForm({
  project,
  setup,
}: {
  project: Project;
  setup: Schemas["Capabilities"];
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const { data: environments = [] } = useQuery(environmentsQuery(project.id));
  const { data: logins = [] } = useQuery({
    ...savedLoginsQuery(project.id),
    enabled: setup.saved_sessions,
  });
  const [place, setPlace] = useState("");
  const environment = environments.find((item) => item.id === place);
  const locked = environment && !environment.allow_writes;
  const start = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.POST("/journeys", {
          body: {
            kind: "journey",
            project_id: project.id,
            objective: String(values.get("goal")).trim(),
            start: String(values.get("start")).trim() || "/",
            environment_id: place || null,
            credential_reference: String(values.get("login") ?? "") || null,
            ask_sign_in: values.get("ask") === "on",
            allow_writes: !locked && values.get("writes") === "on",
            max_steps: Number(values.get("steps")),
            budget: {
              max_tools: 300,
              max_seconds: 300,
              max_model_calls: 30,
              max_tokens: 100_000,
              max_cost_usd: Math.min(0.1, setup.max_run_cost_usd),
            } as Schemas["Budget"],
          },
        }),
      ),
    onSuccess: async ({ run_id }) => {
      void refreshRuns(client);
      await navigate({ to: "/runs/$runId", params: { runId: run_id } });
    },
  });
  return (
    <form
      className="grid gap-6"
      onSubmit={(event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        start.mutate(new FormData(event.currentTarget));
      }}
    >
      <Field
        label="What should it achieve?"
        hint="Say how to see that it worked. The model must show a text on the page as proof."
      >
        {(control) => (
          <Textarea
            {...control}
            name="goal"
            required
            minLength={5}
            maxLength={1000}
            placeholder="Put a blue shirt in the cart and reach the payment page."
          />
        )}
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Start at">
          {(control) => (
            <Input
              {...control}
              name="start"
              className="font-mono"
              pattern="/.*"
              title="Start with /"
              defaultValue="/"
            />
          )}
        </Field>
        <Field label="Most steps">
          {(control) => (
            <Input
              {...control}
              name="steps"
              type="number"
              min={1}
              max={25}
              required
              defaultValue={15}
            />
          )}
        </Field>
        <Field label="Where">
          {(control) => (
            <Select
              {...control}
              value={place}
              onChange={(event) => setPlace(event.target.value)}
            >
              <option value="">Project address</option>
              {environments.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {logins.length > 0 && (
          <Field label="Start signed in">
            {(control) => (
              <Select {...control} name="login" defaultValue="">
                <option value="">No, as a visitor</option>
                {logins.map(({ credential_reference: reference }) => (
                  <option key={reference} value={reference}>
                    {loginName(reference)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
      </div>
      {!place && setup.saved_sessions && (
        <Choice
          kind="checkbox"
          name="ask"
          defaultChecked
          label="Ask me to sign in when the site needs it"
          hint="You sign in yourself in the live browser. The run waits up to 5 minutes, so stay on its page."
        />
      )}
      {locked ? (
        <Notice>{environment.name} only allows looking.</Notice>
      ) : (
        <div className="rounded-lg bg-blocked-wash p-4">
          <Choice
            kind="checkbox"
            name="writes"
            label="It may send made-up data to this site"
            hint="Without this, the browser refuses every request that could change something. Buttons that delete, pay or send messages are never used."
          />
        </div>
      )}
      {start.error && <Notice tone="error">{start.error.message}</Notice>}
      <Button
        type="submit"
        tone="solid"
        size="lg"
        className="justify-self-start"
        pending={start.isPending || start.isSuccess}
      >
        Start journey
      </Button>
      <p className="text-sm text-ink-3">
        Uses {setup.model}. The goal and the visible text of the pages are sent
        to it.
      </p>
    </form>
  );
}
