import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { parseDate } from "~/shared/lib/format";
import { useNow } from "~/shared/lib/hooks";
import { Button } from "~/shared/ui/button";
import { Field, Input } from "~/shared/ui/field";
import { Notice, Panel } from "~/shared/ui/layout";
import { toast } from "~/shared/ui/toast";

type Question = Schemas["RunInputView"];

/** A run can wait for a one-time code that only a person can see. */
export function RunQuestions({
  runId,
  moving,
}: {
  runId: string;
  moving: boolean;
}) {
  const { data = [] } = useQuery({
    queryKey: ["runs", runId, "inputs"],
    queryFn: () =>
      unwrap(
        api.GET("/runs/{run_id}/inputs", {
          params: { path: { run_id: runId } },
        }),
      ),
    enabled: moving,
    refetchInterval: moving ? 2000 : false,
  });
  if (!moving) return null;
  return data.map((item) => (
    <Ask key={item.id} runId={runId} question={item} />
  ));
}

function Ask({ runId, question }: { runId: string; question: Question }) {
  const client = useQueryClient();
  const left = Math.max(
    0,
    Math.round(
      (parseDate(question.expires_at).getTime() - (useNow(1000) || 0)) / 1000,
    ),
  );
  const answer = useMutation({
    mutationFn: (value: string) =>
      unwrap(
        api.POST("/runs/{run_id}/inputs/{input_id}", {
          params: { path: { run_id: runId, input_id: question.id } },
          body: { value },
        }),
      ),
    onSuccess: () => toast("Code sent to the run"),
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["runs", runId, "inputs"] }),
  });
  return (
    <Panel role="alert" className="grid gap-3 p-4">
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          answer.mutate(
            String(new FormData(event.currentTarget).get("code")).trim(),
          );
        }}
      >
        <Field
          label={question.title}
          hint={`The run waits another ${left} seconds. The code is erased after use.`}
          className="min-w-56 flex-1"
        >
          {(control) => (
            <Input
              {...control}
              name="code"
              required
              maxLength={200}
              autoComplete="one-time-code"
              className="font-mono"
            />
          )}
        </Field>
        <Button
          type="submit"
          tone="solid"
          needs="run"
          pending={answer.isPending}
          className="mb-6"
        >
          Send code
        </Button>
      </form>
      {answer.error && <Notice tone="error">{answer.error.message}</Notice>}
    </Panel>
  );
}
