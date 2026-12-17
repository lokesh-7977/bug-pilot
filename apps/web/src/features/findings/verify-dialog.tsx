import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { refreshRuns } from "~/features/runs/queries";
import { environmentsQuery, refreshTests } from "~/features/tests/queries";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Select } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import type { FindingRecordDetail } from "./queries";

/** Repeat the test of one finding after a fix. */
export function VerifyDialog({
  finding,
  onClose,
}: {
  finding: FindingRecordDetail;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const { data: environments } = useQuery(
    environmentsQuery(finding.project_id),
  );
  const [environmentId, setEnvironmentId] = useState("");
  const environment = environments?.find((item) => item.id === environmentId);
  const steps = finding.data.regression_steps;
  const sendsData = Array.isArray(steps) && steps.length > 0;
  const refused = sendsData && environment && !environment.allow_writes;
  const start = useMutation({
    mutationFn: (allowWrites: boolean) =>
      unwrap(
        api.POST("/findings/{finding_id}/verify", {
          params: { path: { finding_id: finding.id } },
          body: {
            environment_id: environmentId || null,
            allow_writes: allowWrites,
          },
        }),
      ),
    onSuccess: async ({ run_id }) => {
      await Promise.all([
        refreshRuns(client),
        refreshTests(client, finding.project_id),
        client.invalidateQueries({ queryKey: ["findings"] }),
      ]);
      await navigate({ to: "/runs/$runId", params: { runId: run_id } });
    },
  });

  return (
    <Dialog
      open
      onOpenChange={onClose}
      title="Check this again"
      description="BugPilot repeats the steps. If they pass, the finding is resolved. If they fail twice, it stays open."
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          start.mutate(values.get("writes") === "on");
        }}
      >
        {environments && environments.length > 0 && (
          <Field label="Where">
            {(control) => (
              <Select
                {...control}
                value={environmentId}
                onChange={(event) => setEnvironmentId(event.target.value)}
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
        )}
        {sendsData &&
          (refused ? (
            <Notice tone="warning">
              {environment.name} only allows tests that change nothing, and this
              one sends a form.
            </Notice>
          ) : (
            <Choice
              kind="checkbox"
              name="writes"
              required
              label="Send the wrong value again"
              hint="This submits the form. Only allow it on a site where that is safe."
            />
          ))}
        {start.error && <Notice tone="error">{start.error.message}</Notice>}
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            type="submit"
            tone="solid"
            pending={start.isPending}
            disabled={Boolean(refused)}
          >
            Check again
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
