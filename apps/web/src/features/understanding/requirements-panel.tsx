import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Check, Pencil, Plus, X } from "lucide-react";
import { useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Select } from "~/shared/ui/field";
import {
  EmptyState,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
} from "~/shared/ui/layout";
import { toastError } from "~/shared/ui/toast";
import { Documents } from "./documents";
import { type Requirement, refreshProject, requirementsQuery } from "./queries";
import { REVIEW, RequirementDialog } from "./requirement-dialog";

type Decide = (status: "accepted" | "rejected") => void;

export function RequirementsPanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const rows = useQuery(requirementsQuery(projectId));
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState<Requirement | "new" | null>(null);
  const review = useMutation({
    mutationFn: (body: { ids: string[]; status: "accepted" | "rejected" }) =>
      unwrap(
        api.POST("/projects/{project_id}/requirements/review", {
          params: { path: { project_id: projectId } },
          body,
        }),
      ),
    onError: toastError,
    onSettled: () => refreshProject(client, projectId),
  });

  if (rows.isPending) return <Skeleton className="h-72" />;
  if (rows.error) return <Notice tone="error">{rows.error.message}</Notice>;
  const open = rows.data.filter((row) => row.status === "proposed");
  const shown = rows.data.filter((row) => !status || row.status === status);

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <Panel>
        <PanelHeader
          title="Requirements"
          description="What the app has to do. Accepted ones count in coverage."
        >
          <div className="flex flex-wrap gap-2">
            {rows.data.length > 0 && (
              <Select
                aria-label="Filter by status"
                className="w-40"
                value={status}
                onChange={(event) => setStatus(event.target.value)}
              >
                <option value="">All</option>
                {Object.entries(REVIEW).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
            <Button needs="write" onClick={() => setEditing("new")}>
              <Plus aria-hidden />
              Write one
            </Button>
          </div>
        </PanelHeader>
        {open.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-accent-wash px-4 py-2.5">
            <p className="max-w-prose">
              {plural(open.length, "requirement")} to review, copied from your
              documents word for word.
            </p>
            <Button
              needs="approve"
              pending={review.isPending}
              onClick={() =>
                review.mutate({
                  ids: open.slice(0, 500).map((row) => row.id),
                  status: "accepted",
                })
              }
            >
              Accept all
            </Button>
          </div>
        )}
        {rows.data.length === 0 ? (
          <EmptyState icon={BookOpen} title="No requirements yet">
            Add a document and BugPilot picks out the rules in it, or write them
            yourself.
          </EmptyState>
        ) : shown.length === 0 ? (
          <p className="px-4 py-10 text-center text-ink-2">Nothing matches.</p>
        ) : (
          <ul>
            {shown.map((row) => (
              <RequirementRow
                key={row.id}
                row={row}
                onEdit={() => setEditing(row)}
                onDecide={(next) =>
                  review.mutate({ ids: [row.id], status: next })
                }
              />
            ))}
          </ul>
        )}
      </Panel>
      <Documents projectId={projectId} requirements={rows.data} />
      {editing && (
        <RequirementDialog
          projectId={projectId}
          requirement={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

function RequirementRow({
  row,
  onEdit,
  onDecide,
}: {
  row: Requirement;
  onEdit: () => void;
  onDecide: Decide;
}) {
  const dropped = row.status === "rejected" || row.status === "outdated";
  const about = [
    row.feature,
    REVIEW[row.status],
    row.status === "accepted" &&
      (row.tests ? plural(row.tests, "test") : "no test"),
    row.source && `from ${row.source}`,
  ].filter(Boolean);
  return (
    <li className="flex items-start justify-between gap-4 border-t border-line px-4 py-3 first:border-t-0">
      <div className="grid min-w-0 gap-0.5">
        <p className={dropped ? "text-ink-3 line-through" : undefined}>
          {row.text}
        </p>
        <p className="text-sm text-ink-3">
          <span className="font-mono">{row.key}</span>, {about.join(", ")}
        </p>
        {row.history.length > 0 && (
          <details className="text-sm text-ink-2">
            <summary className="cursor-pointer">
              Version {row.version}, see what changed
            </summary>
            <ul className="mt-1 grid gap-1 border-l-2 border-line pl-3">
              {row.history.map((old) => (
                <li key={old.version}>
                  Version {old.version}: {old.text}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
      <div className="flex shrink-0 gap-1">
        {row.status === "proposed" && (
          <>
            <Button
              needs="approve"
              tone="ghost"
              size="icon"
              aria-label={`Reject ${row.key}`}
              onClick={() => onDecide("rejected")}
            >
              <X aria-hidden />
            </Button>
            <Button
              needs="approve"
              tone="ghost"
              size="icon"
              aria-label={`Accept ${row.key}`}
              onClick={() => onDecide("accepted")}
            >
              <Check aria-hidden />
            </Button>
          </>
        )}
        <Button
          needs="write"
          tone="ghost"
          size="icon"
          aria-label={`Edit ${row.key}`}
          onClick={onEdit}
        >
          <Pencil aria-hidden />
        </Button>
      </div>
    </li>
  );
}
