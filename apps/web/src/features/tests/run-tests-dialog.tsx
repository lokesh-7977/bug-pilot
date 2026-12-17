import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { savedLoginsQuery } from "~/features/projects/queries";
import { refreshRuns } from "~/features/runs/queries";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Select } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { formatDateTime } from "~/shared/ui/time";
import { environmentsQuery, type TestCase } from "./queries";

type Props = {
  projectId: string;
  /** What the run is called in the history. */
  name: string;
  tests: Pick<TestCase, "id" | "risk">[];
  suiteId?: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/** Where to run, and what the tests may do there. Nothing that changes data is on by default. */
export function RunTestsDialog({
  projectId,
  name,
  tests,
  suiteId,
  open,
  onOpenChange,
}: Props) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const { data: environments } = useQuery(environmentsQuery(projectId));
  const { data: logins } = useQuery(savedLoginsQuery(projectId));
  const [environmentId, setEnvironmentId] = useState("");
  const [writes, setWrites] = useState(false);
  const environment = environments?.find((item) => item.id === environmentId);
  const changing = tests.filter((item) => item.risk !== "read_only").length;
  const destructive = tests.filter(
    (item) => item.risk === "destructive",
  ).length;
  const readOnlyPlace = environment && !environment.allow_writes;

  const start = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.POST("/test-runs", {
          body: {
            kind: "tests",
            project_id: projectId,
            objective: name,
            suite_id: suiteId ?? null,
            case_ids: suiteId ? [] : tests.map((item) => item.id),
            environment_id: environmentId || null,
            credential_reference: String(values.get("login") ?? "") || null,
            allow_writes: writes && !readOnlyPlace,
            allow_destructive: writes && values.get("destructive") === "on",
            concurrency: Number(values.get("concurrency")),
            evidence: values.get("evidence") as "failures" | "always" | "never",
            trigger: "manual",
            revision: "",
            branch: "",
          },
        }),
      ),
    onSuccess: async ({ run_id }) => {
      await refreshRuns(client);
      onOpenChange(false);
      await navigate({ to: "/runs/$runId", params: { runId: run_id } });
    },
  });

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Run ${plural(tests.length, "test")}`}
      description={name}
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          start.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field
          label="Where"
          hint={
            environments?.length
              ? undefined
              : "Add environments to run the same tests on staging or production."
          }
        >
          {(control) => (
            <Select
              {...control}
              value={environmentId}
              onChange={(event) => setEnvironmentId(event.target.value)}
            >
              <option value="">Project address</option>
              {environments?.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {logins && logins.length > 0 && (
          <Field label="Saved login">
            {(control) => (
              <Select {...control} name="login" defaultValue="">
                <option value="">None</option>
                {logins.map((item) => (
                  <option
                    key={item.credential_reference}
                    value={item.credential_reference}
                  >
                    Saved {formatDateTime(item.created_at)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
        <Field
          label="Tests at the same time"
          hint="Tests that change data always take turns."
        >
          {(control) => (
            <Select {...control} name="concurrency" defaultValue="1">
              {[1, 2, 3, 4].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field
          label="Recordings"
          hint="Always also keeps a Playwright trace, except for tests that sign in or use secrets."
        >
          {(control) => (
            <Select {...control} name="evidence" defaultValue="failures">
              <option value="failures">Video when a test does not pass</option>
              <option value="always">Always</option>
              <option value="never">Never</option>
            </Select>
          )}
        </Field>
        {changing > 0 &&
          (readOnlyPlace ? (
            <Notice tone="warning">
              {environment.name} only allows tests that change nothing.{" "}
              {plural(changing, "test")} will be blocked.
            </Notice>
          ) : (
            <Choice
              kind="checkbox"
              checked={writes}
              onChange={(event) => setWrites(event.target.checked)}
              label={`Let ${plural(changing, "test")} send made-up data`}
              hint="They fill in forms or send requests. Only allow this on a site where that is safe."
            />
          ))}
        {destructive > 0 && writes && !readOnlyPlace && (
          <Choice
            kind="checkbox"
            name="destructive"
            label={`Also run ${plural(destructive, "test")} that may delete or pay for something`}
            hint="These never run in production."
          />
        )}
        {start.error && <Notice tone="error">{start.error.message}</Notice>}
        <DialogActions>
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" tone="solid" pending={start.isPending}>
            Run tests
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
