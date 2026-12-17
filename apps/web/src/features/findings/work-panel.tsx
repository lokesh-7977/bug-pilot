import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useRef } from "react";
import { api, unwrap } from "~/shared/api/client";
import { cn } from "~/shared/lib/cn";
import { Button } from "~/shared/ui/button";
import { Field, Select, Textarea } from "~/shared/ui/field";
import { Panel, PanelHeader } from "~/shared/ui/layout";
import { toast, toastError } from "~/shared/ui/toast";
import type { FindingRecordDetail } from "./queries";

type Stage = FindingRecordDetail["stage"];

/** The way of a finding. The last step is taken by a test and not by a person. */
const STEPS: { stage: Stage; label: string }[] = [
  { stage: "open", label: "Open" },
  { stage: "assigned", label: "Assigned" },
  { stage: "in_progress", label: "In progress" },
  { stage: "fix_submitted", label: "Fix submitted" },
  { stage: "verification_pending", label: "Being checked" },
  { stage: "closed", label: "Closed" },
];

export const stageLabel = (stage: Stage) =>
  STEPS.find((step) => step.stage === stage)?.label ?? stage;

export function WorkPanel({
  finding,
  onCheck,
}: {
  finding: FindingRecordDetail;
  onCheck: () => void;
}) {
  const client = useQueryClient();
  const params = { path: { finding_id: finding.id } };
  const change = useMutation({
    mutationFn: (body: {
      stage?: "open" | "in_progress" | "fix_submitted";
      assignee?: string;
    }) =>
      unwrap(
        api.PATCH("/findings/{finding_id}", {
          params,
          body: { note: "", ...body },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: ["findings"] }),
    onError: toastError,
  });
  const now = STEPS.findIndex((step) => step.stage === finding.stage);
  const closed = finding.stage === "closed";

  return (
    <Panel>
      <PanelHeader title="Work" />
      <div className="grid gap-4 p-4">
        <ol className="grid gap-1.5">
          {STEPS.map((step, index) => (
            <li
              key={step.stage}
              aria-current={index === now ? "step" : undefined}
              className={cn(
                "flex items-center gap-2.5",
                index === now ? "font-medium" : "text-ink-3",
              )}
            >
              <span
                aria-hidden
                className={cn(
                  "size-2 rounded-full border border-line-strong",
                  index < now && "border-ink-3 bg-ink-3",
                  index === now && "border-ink bg-ink",
                )}
              />
              {step.label}
              {step.stage === "verification_pending" &&
                index === now &&
                finding.verify_run_id && (
                  <Link
                    to="/runs/$runId"
                    params={{ runId: finding.verify_run_id }}
                    className="text-sm font-normal underline underline-offset-4"
                  >
                    open run
                  </Link>
                )}
            </li>
          ))}
        </ol>
        <Field label="Who works on it">
          {(control) => (
            <Select
              {...control}
              value={finding.assignee}
              disabled={change.isPending}
              onChange={(event) =>
                change.mutate({ assignee: event.target.value })
              }
            >
              <option value="">Nobody</option>
              {finding.people.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {!closed && (
          <div className="flex flex-wrap gap-2">
            {(finding.stage === "open" || finding.stage === "assigned") && (
              <Button
                size="sm"
                needs="write"
                pending={change.isPending}
                onClick={() => change.mutate({ stage: "in_progress" })}
              >
                Start work
              </Button>
            )}
            {finding.stage === "in_progress" && (
              <Button
                size="sm"
                needs="write"
                pending={change.isPending}
                onClick={() => change.mutate({ stage: "fix_submitted" })}
              >
                Fix submitted
              </Button>
            )}
            {finding.stage === "fix_submitted" && (
              <>
                {finding.can_save_test && (
                  <Button size="sm" needs="run" onClick={onCheck}>
                    Check the fix
                  </Button>
                )}
                <Button
                  size="sm"
                  tone="ghost"
                  needs="write"
                  pending={change.isPending}
                  onClick={() => change.mutate({ stage: "in_progress" })}
                >
                  Back to work
                </Button>
              </>
            )}
          </div>
        )}
        {finding.can_save_test && !closed && (
          <p className="text-sm text-ink-3">
            It is resolved when its test passes, not when somebody says so.
          </p>
        )}
      </div>
    </Panel>
  );
}

export function CommentForm({ findingId }: { findingId: string }) {
  const client = useQueryClient();
  const form = useRef<HTMLFormElement>(null);
  const send = useMutation({
    mutationFn: (text: string) =>
      unwrap(
        api.POST("/findings/{finding_id}/comments", {
          params: { path: { finding_id: findingId } },
          body: { text },
        }),
      ),
    onSuccess: async () => {
      form.current?.reset();
      toast("Comment added");
      await client.invalidateQueries({ queryKey: ["findings"] });
    },
    onError: toastError,
  });
  return (
    <form
      ref={form}
      className="grid gap-2 border-b border-line p-4"
      onSubmit={(event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const text = String(new FormData(event.currentTarget).get("text"));
        if (text.trim()) send.mutate(text);
      }}
    >
      <Textarea
        name="text"
        aria-label="Comment"
        placeholder="Write a comment"
        maxLength={4000}
        required
        className="min-h-16"
      />
      <Button
        type="submit"
        size="sm"
        needs="write"
        className="justify-self-start"
        pending={send.isPending}
      >
        Add comment
      </Button>
    </form>
  );
}
