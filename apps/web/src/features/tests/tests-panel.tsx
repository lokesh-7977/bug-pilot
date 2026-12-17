import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { FlaskConical, Play, Plus } from "lucide-react";
import { useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { humanize, plural } from "~/shared/lib/format";
import { Allowed } from "~/shared/ui/access";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Input, Select } from "~/shared/ui/field";
import {
  EmptyState,
  Notice,
  Panel,
  Skeleton,
  Table,
  Td,
  Th,
} from "~/shared/ui/layout";
import { Status, StatusIcon, statusLook } from "~/shared/ui/status";
import { toast, toastError } from "~/shared/ui/toast";
import { HealingPanel } from "./healing-panel";
import {
  KINDS,
  RISKS,
  refreshTests,
  type TestCase,
  testsQuery,
} from "./queries";
import { RunTestsDialog } from "./run-tests-dialog";

const SHOWN = 100;

export function RecentResults({ results }: { results: string[] }) {
  if (!results.length) return <span className="text-ink-3">Not run yet</span>;
  return (
    <span className="flex gap-1">
      {results.slice(0, 5).map((status, index) => (
        <StatusIcon
          // biome-ignore lint/suspicious/noArrayIndexKey: results have no identity of their own
          key={index}
          status={status}
          className={index ? "opacity-60" : undefined}
        />
      ))}
      <span className="sr-only">
        Newest first:{" "}
        {results
          .slice(0, 5)
          .map((s) => statusLook(s).label)
          .join(", ")}
      </span>
    </span>
  );
}

export function TestsPanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const tests = useQuery(testsQuery(projectId));
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [text, setText] = useState("");
  const [status, setStatus] = useState("");
  const [running, setRunning] = useState(false);
  const [limit, setLimit] = useState(SHOWN);
  const decide = useMutation({
    mutationFn: async (next: "approved" | "rejected") => {
      for (const id of chosen) {
        await unwrap(
          api.PATCH("/tests/{case_id}", {
            params: { path: { case_id: id } },
            body: { status: next, status_reason: "", note: "" },
          }),
        );
      }
    },
    onSuccess: (_, next) => {
      toast(`${plural(chosen.size, "test")} ${next}`);
      setChosen(new Set());
    },
    onSettled: () => refreshTests(client, projectId),
    onError: toastError,
  });

  if (tests.isPending) return <Skeleton className="h-60" />;
  if (tests.error) return <Notice tone="error">{tests.error.message}</Notice>;

  const words = text.trim().toLowerCase();
  const shown = tests.data.filter(
    (item) =>
      (!status || item.status === status) &&
      (!words || `${item.title} ${item.feature}`.toLowerCase().includes(words)),
  );
  const selected = tests.data.filter((item) => chosen.has(item.id));
  const runnable = selected.length
    ? selected.filter((item) => item.status !== "rejected")
    : tests.data.filter((item) => item.status === "approved");
  const drafts = tests.data.filter((item) => item.status === "draft").length;
  const toggle = (item: TestCase) =>
    setChosen((previous) => {
      const next = new Set(previous);
      if (!next.delete(item.id)) next.add(item.id);
      return next;
    });

  const add = (
    <Allowed needs="write">
      <Link
        to="/tests/new"
        search={{ project: projectId }}
        className={buttonStyle({})}
      >
        <Plus aria-hidden />
        New test
      </Link>
    </Allowed>
  );

  return (
    <div className="grid gap-6">
      <HealingPanel projectId={projectId} />
      {tests.data.length === 0 ? (
        <Panel>
          <EmptyState
            icon={FlaskConical}
            title="No saved tests yet"
            action={add}
          >
            Save one from a finding, make them from an API specification, or
            write your own.
          </EmptyState>
        </Panel>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              type="search"
              aria-label="Find a test"
              placeholder="Find a test"
              className="w-56"
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
            <Select
              aria-label="State"
              className="w-40"
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="">Any state</option>
              <option value="approved">Approved</option>
              <option value="draft">Waiting for approval</option>
              <option value="rejected">Rejected</option>
              <option value="disabled">Switched off</option>
            </Select>
            <div className="ml-auto flex flex-wrap gap-2">
              {chosen.size > 0 && (
                <>
                  <Button
                    needs="approve"
                    pending={decide.isPending}
                    onClick={() => decide.mutate("approved")}
                  >
                    Approve
                  </Button>
                  <Button
                    needs="approve"
                    disabled={decide.isPending}
                    onClick={() => decide.mutate("rejected")}
                  >
                    Reject
                  </Button>
                </>
              )}
              {add}
              <Button
                needs="run"
                tone="solid"
                disabled={!runnable.length || runnable.length > 200}
                onClick={() => setRunning(true)}
              >
                <Play aria-hidden />
                {selected.length
                  ? `Run ${plural(runnable.length, "test")}`
                  : "Run all approved"}
              </Button>
            </div>
          </div>
          {drafts > 0 && !status && (
            <Notice>
              {plural(drafts, "test")} {drafts === 1 ? "waits" : "wait"} for
              approval.{" "}
              <button
                type="button"
                className="font-medium underline underline-offset-4"
                onClick={() => setStatus("draft")}
              >
                Show {drafts === 1 ? "it" : "them"}
              </button>
            </Notice>
          )}
          <Panel>
            <Table>
              <thead>
                <tr>
                  <Th className="w-8">
                    <input
                      type="checkbox"
                      aria-label="Select all shown tests"
                      className="size-4 accent-[var(--ink)]"
                      checked={
                        shown.length > 0 && shown.every((i) => chosen.has(i.id))
                      }
                      onChange={(event) =>
                        setChosen(
                          event.target.checked
                            ? new Set(shown.map((item) => item.id))
                            : new Set(),
                        )
                      }
                    />
                  </Th>
                  <Th>Test</Th>
                  <Th>State</Th>
                  <Th className="hidden md:table-cell">Effect</Th>
                  <Th className="hidden md:table-cell">Latest results</Th>
                </tr>
              </thead>
              <tbody>
                {shown.slice(0, limit).map((item) => (
                  <tr key={item.id} className="hover:bg-tint/50">
                    <Td>
                      <input
                        type="checkbox"
                        aria-label={`Select ${item.title}`}
                        className="mt-1 size-4 accent-[var(--ink)]"
                        checked={chosen.has(item.id)}
                        onChange={() => toggle(item)}
                      />
                    </Td>
                    <Td className="sm:min-w-72">
                      <Link
                        to="/tests/$testId"
                        params={{ testId: item.id }}
                        className="font-medium underline-offset-4 hover:underline"
                      >
                        {item.title}
                      </Link>
                      <span className="flex flex-wrap gap-x-3 text-sm text-ink-3">
                        {KINDS[item.kind]}
                        {item.feature && <span>{humanize(item.feature)}</span>}
                        {item.flaky && <span>Unstable</span>}
                      </span>
                      {item.status === "draft" && item.status_reason && (
                        <span className="block text-sm text-ink-2">
                          {item.status_reason}
                        </span>
                      )}
                    </Td>
                    <Td>
                      <Status
                        status={
                          item.status === "approved" ? "ready" : item.status
                        }
                      />
                    </Td>
                    <Td className="hidden whitespace-nowrap text-ink-2 md:table-cell">
                      {RISKS[item.risk]}
                    </Td>
                    <Td className="hidden md:table-cell">
                      <RecentResults results={item.recent} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {shown.length === 0 && (
              <p className="border-t border-line px-4 py-8 text-center text-ink-2">
                No tests match.
              </p>
            )}
          </Panel>
          {shown.length > limit && (
            <Button
              className="justify-self-center"
              onClick={() => setLimit(limit + SHOWN)}
            >
              Show more of {shown.length} tests
            </Button>
          )}
        </>
      )}
      {running && (
        <RunTestsDialog
          projectId={projectId}
          name={
            selected.length
              ? runnable.length === 1
                ? (runnable[0]?.title ?? "Selected tests")
                : "Selected tests"
              : "All approved tests"
          }
          tests={runnable}
          open
          onOpenChange={setRunning}
        />
      )}
    </div>
  );
}
