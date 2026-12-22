import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import {
  ArrowDown,
  ArrowUp,
  ChevronRight,
  Database,
  Download,
  Search,
} from "lucide-react";
import { Fragment, type ReactNode, useEffect, useState } from "react";
import { cn } from "~/shared/lib/cn";
import {
  formatMilliseconds,
  formatNumber,
  pagePath,
  plural,
} from "~/shared/lib/format";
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
import { Status, statusLook } from "~/shared/ui/status";
import { artifactUrl } from "./queries";
import { NEEDS_WORK, TestPromptButton } from "./test-prompt";
import {
  CASE_STATUSES,
  type CaseFilters,
  type CaseRow,
  casesQuery,
  exportUrl,
  KINDS_OF_TEST,
  PAGE_ROWS,
  type SortKey,
} from "./workflows";

/** Every test of a run or of one workflow: what went in, what should happen, what happened. */
export function ValueTable({
  runId,
  moving,
  filters,
  workflow,
  failing,
}: {
  runId: string;
  moving: boolean;
  filters: CaseFilters;
  workflow?: string;
  /** Some tests did not pass, whatever the filters show. */
  failing: boolean;
}) {
  const navigate = useNavigate();
  const set = (change: CaseFilters) =>
    navigate({
      to: ".",
      replace: true,
      resetScroll: false,
      search: (previous: Record<string, unknown>) => ({
        ...previous,
        at: undefined,
        ...change,
      }),
    });
  const { data, error } = useQuery(
    casesQuery(runId, filters, moving, workflow),
  );
  const filtered = Boolean(filters.q || filters.category || filters.result);
  const at = filters.at ?? 0;

  const sortBy = (key: SortKey) =>
    set(
      filters.sort === key
        ? filters.down
          ? { sort: undefined, down: undefined }
          : { down: true }
        : { sort: key, down: undefined },
    );
  const heading = (key: SortKey, label: string, className?: string) => (
    <Th
      className={className}
      aria-sort={
        filters.sort === key
          ? filters.down
            ? "descending"
            : "ascending"
          : undefined
      }
    >
      <button
        type="button"
        className="inline-flex items-center gap-1 hover:text-ink"
        onClick={() => sortBy(key)}
      >
        {label}
        {filters.sort === key &&
          (filters.down ? (
            <ArrowDown className="size-3.5" aria-hidden />
          ) : (
            <ArrowUp className="size-3.5" aria-hidden />
          ))}
      </button>
    </Th>
  );

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <SearchBox value={filters.q ?? ""} onChange={(q) => set({ q })} />
        <Select
          aria-label="Kind of test"
          className="w-48"
          value={filters.category ?? ""}
          onChange={(event) =>
            set({ category: event.target.value || undefined })
          }
        >
          <option value="">Any kind of test</option>
          {Object.entries(KINDS_OF_TEST).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Result"
          className="w-40"
          value={filters.result ?? ""}
          onChange={(event) =>
            set({
              result: (event.target.value ||
                undefined) as CaseFilters["result"],
            })
          }
        >
          <option value="">Any result</option>
          {CASE_STATUSES.map((key) => (
            <option key={key} value={key}>
              {statusLook(key).label}
            </option>
          ))}
        </Select>
        <span className="ml-auto flex items-center gap-2">
          <span className="text-sm text-ink-3" role="status">
            {data ? plural(data.total, "test") : ""}
          </span>
          {failing && !moving && (
            <TestPromptButton runId={runId} workflow={workflow} />
          )}
          {(["csv", "json"] as const).map((kind) => (
            <a
              key={kind}
              href={exportUrl(runId, kind, filters, workflow)}
              download
              className={buttonStyle()}
            >
              <Download aria-hidden />
              {kind.toUpperCase()}
            </a>
          ))}
        </span>
      </div>
      {error && <Notice tone="error">{error.message}</Notice>}
      <Panel>
        {!data ? (
          <div className="grid gap-2 p-4">
            <Skeleton className="h-9" />
            <Skeleton className="h-9" />
            <Skeleton className="h-9" />
          </div>
        ) : data.items.length === 0 ? (
          <EmptyState
            icon={Database}
            title={
              filtered
                ? "No test matches these filters"
                : "No tests planned yet"
            }
          >
            {!filtered &&
              "The tests of a workflow are listed here as soon as it starts."}
          </EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th className="w-8 pr-0">
                  <span className="sr-only">Show details</span>
                </Th>
                {heading("title", "Test")}
                {heading("value", "Value")}
                {heading("category", "Kind", "hidden lg:table-cell")}
                <Th className="hidden xl:table-cell">What happened</Th>
                {heading("status", "Result")}
                {heading(
                  "duration_ms",
                  "Time",
                  "hidden text-right md:table-cell",
                )}
              </tr>
            </thead>
            <tbody>
              {data.items.map((item) => (
                <Row
                  key={item.id}
                  runId={runId}
                  item={item}
                  named={!workflow}
                />
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
      {data && data.total > PAGE_ROWS && (
        <div className="flex items-center justify-end gap-3 text-sm text-ink-2">
          {formatNumber(at + 1)} to{" "}
          {formatNumber(Math.min(at + PAGE_ROWS, data.total))} of{" "}
          {formatNumber(data.total)}
          <Button
            disabled={at === 0}
            onClick={() =>
              set({ at: Math.max(0, at - PAGE_ROWS) || undefined })
            }
          >
            Previous
          </Button>
          <Button
            disabled={at + PAGE_ROWS >= data.total}
            onClick={() => set({ at: at + PAGE_ROWS })}
          >
            Next
          </Button>
        </div>
      )}
    </div>
  );
}

/** Waits for a pause in typing, so that not every letter asks the server. */
function SearchBox({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string | undefined) => void;
}) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onChange(text || undefined), 300);
    return () => clearTimeout(timer);
  });
  return (
    <span className="relative w-full sm:w-64">
      <Search
        className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-ink-3"
        aria-hidden
      />
      <Input
        type="search"
        aria-label="Search tests"
        placeholder="Search tests and values"
        className="pl-8"
        maxLength={200}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
    </span>
  );
}

function Row({
  runId,
  item,
  named,
}: {
  runId: string;
  item: CaseRow;
  named: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Fragment>
      <tr className="hover:bg-tint/50">
        <Td className="pr-0">
          <button
            type="button"
            aria-expanded={open}
            aria-label={`Details of ${item.title}`}
            onClick={() => setOpen(!open)}
            className="grid size-6 place-items-center rounded-sm hover:bg-tint"
          >
            <ChevronRight
              className={cn("size-4 transition-transform", open && "rotate-90")}
              aria-hidden
            />
          </button>
        </Td>
        <Td className="sm:min-w-52">
          <span className="font-medium">{item.title}</span>
          <span className="block text-sm text-ink-3">
            {named ? item.workflow_name : item.field || pagePath(item.page_url)}
          </span>
        </Td>
        <Td className="max-w-64">
          <span className="line-clamp-2 font-mono text-sm [overflow-wrap:anywhere]">
            {item.value}
          </span>
        </Td>
        <Td className="hidden whitespace-nowrap lg:table-cell">
          {KINDS_OF_TEST[item.category] ?? item.category}
        </Td>
        <Td className="hidden max-w-80 xl:table-cell">
          <span className="line-clamp-2 text-ink-2">{item.actual}</span>
        </Td>
        <Td>
          <Status status={item.status} />
        </Td>
        <Td className="hidden whitespace-nowrap text-right font-mono text-sm md:table-cell">
          {item.duration_ms ? formatMilliseconds(item.duration_ms) : ""}
        </Td>
      </tr>
      {open && (
        <tr>
          <td colSpan={7} className="bg-tint/40 px-4 py-4 sm:pl-12">
            <Details runId={runId} item={item} />
          </td>
        </tr>
      )}
    </Fragment>
  );
}

function Details({ runId, item }: { runId: string; item: CaseRow }) {
  const facts: [string, ReactNode][] = [
    ["Expected", item.expected],
    ["Where that comes from", item.oracle],
    ["What happened", item.actual || "Not executed yet"],
    ["Before the test", item.preconditions],
    ["Action", item.action],
    ["Left behind", item.cleanup],
    ["Seed", item.seed],
  ];
  const values = Object.entries(item.values);
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_auto]">
      <div className="grid max-w-3xl content-start gap-4">
        <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(9rem,auto)_minmax(0,1fr)]">
          {facts
            .filter(([, value]) => value !== "" && value !== null)
            .map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-ink-3">{label}</dt>
                <dd className="[overflow-wrap:anywhere]">{value}</dd>
              </div>
            ))}
        </dl>
        {values.length > 0 && (
          <div>
            <h4 className="mb-1 font-medium">Values in the form</h4>
            <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[minmax(9rem,auto)_minmax(0,1fr)]">
              {values.map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-ink-3">{label}</dt>
                  <dd className="font-mono text-sm [overflow-wrap:anywhere]">
                    {value}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        )}
        {item.findings.map((id) => (
          <Link
            key={id}
            to="."
            search={{ view: "findings", finding: id }}
            className="w-fit underline underline-offset-4"
          >
            Open the finding
          </Link>
        ))}
        {NEEDS_WORK.includes(item.status) && (
          <div>
            <TestPromptButton runId={runId} testId={item.id} />
          </div>
        )}
      </div>
      {item.evidence.map((name) => (
        <a
          key={name}
          href={artifactUrl(runId, name)}
          target="_blank"
          rel="noreferrer"
          className="block w-64 self-start"
        >
          <img
            src={artifactUrl(runId, name)}
            alt={`The page after “${item.title}”`}
            loading="lazy"
            className="w-full rounded-md border border-line"
          />
        </a>
      ))}
    </div>
  );
}
