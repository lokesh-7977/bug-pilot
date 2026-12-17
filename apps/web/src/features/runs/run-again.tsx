import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { RotateCcw } from "lucide-react";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { toastError } from "~/shared/ui/toast";
import { type RunSummary, refreshRuns } from "./queries";

/** Starts a new run with the same settings. The old one stays as it is. */
export function RunAgain({ run }: { run: RunSummary }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const { total = 0, passed = 0 } = run.tests ?? {};
  const again = useMutation({
    mutationFn: (failed_only: boolean) =>
      unwrap(
        api.POST("/runs/{run_id}/again", {
          params: { path: { run_id: run.id } },
          body: { failed_only },
        }),
      ),
    onSuccess: async ({ run_id }) => {
      await refreshRuns(client);
      await navigate({ to: "/runs/$runId", params: { runId: run_id } });
    },
    onError: toastError,
  });
  return (
    <>
      {run.kind === "tests" && passed > 0 && passed < total && (
        <Button
          needs="run"
          pending={again.isPending && again.variables}
          disabled={again.isPending}
          onClick={() => again.mutate(true)}
        >
          Run the {total - passed} that did not pass
        </Button>
      )}
      <Button
        needs="run"
        pending={again.isPending && !again.variables}
        disabled={again.isPending}
        onClick={() => again.mutate(false)}
      >
        <RotateCcw aria-hidden />
        Run again
      </Button>
    </>
  );
}
