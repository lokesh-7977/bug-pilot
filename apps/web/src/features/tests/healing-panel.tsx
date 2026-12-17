import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Code, Panel, PanelHeader } from "~/shared/ui/layout";
import { toast, toastError } from "~/shared/ui/toast";
import { healingQuery, refreshTests } from "./queries";

const shown = (target: Record<string, unknown>) =>
  Object.entries(target)
    .filter(([, value]) => value)
    .map(([key, value]) => `${key.replace("_", " ")}: ${value}`)
    .join(", ");

/** Elements that moved. A test keeps its old description until someone approves the new one. */
export function HealingPanel({
  projectId,
  caseId,
}: {
  projectId: string;
  /** Show only what concerns this test. */
  caseId?: string;
}) {
  const client = useQueryClient();
  const { data } = useQuery(healingQuery(projectId));
  const waiting =
    data?.filter(
      (item) =>
        item.status === "proposed" && (!caseId || item.case_id === caseId),
    ) ?? [];
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      unwrap(
        api.POST("/healing/{event_id}/decision", {
          params: { path: { event_id: id } },
          body: { approve },
        }),
      ),
    onSuccess: (item) =>
      toast(item.status === "approved" ? "Test updated" : "Test left as it is"),
    onError: toastError,
    onSettled: () => refreshTests(client, projectId),
  });
  if (!waiting.length) return null;

  return (
    <Panel>
      <PanelHeader
        title={`${plural(waiting.length, "element")} moved`}
        description="These tests passed with a close match. Approve the new description, or fix the page. Checks are never changed."
      />
      <ul>
        {waiting.map((item) => (
          <li
            key={item.id}
            className="flex flex-wrap items-center justify-between gap-4 border-t border-line px-4 py-3 first:border-t-0"
          >
            <div className="grid min-w-0 gap-1">
              <Link
                to="/tests/$testId"
                params={{ testId: item.case_id }}
                className="font-medium underline-offset-4 hover:underline"
              >
                {item.case_title}, step {item.step + 1}
              </Link>
              <span className="text-sm text-ink-2">{item.reason}</span>
              <span className="text-sm">
                <Code>{shown(item.before)}</Code> becomes{" "}
                <Code>{shown(item.after)}</Code>
              </span>
            </div>
            <div className="flex gap-2">
              <Button
                needs="approve"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ id: item.id, approve: false })}
              >
                Reject
              </Button>
              <Button
                needs="approve"
                tone="solid"
                pending={decide.isPending && decide.variables.id === item.id}
                onClick={() => decide.mutate({ id: item.id, approve: true })}
              >
                Approve
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
