import { useNavigate } from "@tanstack/react-router";
import { ChevronRight, Database } from "lucide-react";
import { Fragment, useState } from "react";
import { cn } from "~/shared/lib/cn";
import { pagePath } from "~/shared/lib/format";
import { Select } from "~/shared/ui/field";
import { EmptyState, Panel, Table, Td, Th } from "~/shared/ui/layout";
import { Status, statusLook } from "~/shared/ui/status";
import { type RunModel, testStatus } from "./model";
import type { Dataset } from "./queries";
import { ValueList } from "./test-detail";

const CATEGORIES = [
  "positive",
  "negative",
  "boundary",
  "relationship",
  "security",
  "error",
] as const;
export const EXPECTED = ["accept", "reject"] as const;
export type DataFilters = {
  category?: string;
  expected?: (typeof EXPECTED)[number];
  result?: string;
};

const CATEGORY_NAMES: Record<(typeof CATEGORIES)[number], string> = {
  positive: "Correct input",
  negative: "Wrong input",
  boundary: "Edge of a limit",
  relationship: "Fields that must agree",
  security: "Unusual text",
  error: "Faults",
};
const EXPECTED_NAMES = {
  accept: "Accepted",
  reject: "Refused",
  handle: "Handled without an error",
};

export function TestDataView({
  model,
  filters,
}: {
  model: RunModel;
  filters: DataFilters;
}) {
  const navigate = useNavigate();
  const set = (change: DataFilters) =>
    navigate({
      to: ".",
      replace: true,
      search: (previous: Record<string, unknown>) => ({
        ...previous,
        ...change,
      }),
    });
  const statuses = [
    ...new Set(model.datasets.map((item) => testStatus(model, item))),
  ];
  const shown = model.datasets.filter(
    (item) =>
      (!filters.category || item.category === filters.category) &&
      (!filters.expected || item.expected === filters.expected) &&
      (!filters.result || testStatus(model, item) === filters.result),
  );

  if (model.datasets.length === 0) {
    return (
      <Panel>
        <EmptyState icon={Database} title="No test data">
          BugPilot makes up values for each form it finds. This run has not
          found a form.
        </EmptyState>
      </Panel>
    );
  }

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          aria-label="Kind of input"
          className="w-52"
          value={filters.category ?? ""}
          onChange={(event) =>
            set({
              category: event.target.value || undefined,
            })
          }
        >
          <option value="">Any kind of input</option>
          {CATEGORIES.map((value) => (
            <option key={value} value={value}>
              {CATEGORY_NAMES[value]}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Expected result"
          className="w-52"
          value={filters.expected ?? ""}
          onChange={(event) =>
            set({
              expected: (event.target.value ||
                undefined) as DataFilters["expected"],
            })
          }
        >
          <option value="">Any expectation</option>
          {EXPECTED.map((value) => (
            <option key={value} value={value}>
              Should be {EXPECTED_NAMES[value].toLowerCase()}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Result"
          className="w-44"
          value={filters.result ?? ""}
          onChange={(event) => set({ result: event.target.value || undefined })}
        >
          <option value="">Any result</option>
          {statuses.map((value) => (
            <option key={value} value={value}>
              {statusLook(value).label}
            </option>
          ))}
        </Select>
        <span className="ml-auto text-sm text-ink-3" role="status">
          {shown.length} of {model.datasets.length}
        </span>
      </div>
      <Panel>
        {shown.length === 0 ? (
          <EmptyState icon={Database} title="Nothing matches these filters" />
        ) : (
          <Table>
            <thead>
              <tr>
                <Th className="w-8 pr-0">
                  <span className="sr-only">Show values</span>
                </Th>
                <Th>Test</Th>
                <Th className="hidden md:table-cell">Kind</Th>
                <Th className="hidden md:table-cell">Should be</Th>
                <Th>Result</Th>
              </tr>
            </thead>
            <tbody>
              {shown.map((item) => (
                <DataRow key={item.id} model={model} dataset={item} />
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
    </div>
  );
}

function DataRow({ model, dataset }: { model: RunModel; dataset: Dataset }) {
  const [open, setOpen] = useState(false);
  const form = model.forms.find((item) => item.index === dataset.form_index);
  return (
    <Fragment>
      <tr className="hover:bg-tint/50">
        <Td className="pr-0">
          <button
            type="button"
            aria-expanded={open}
            aria-label={`Values for ${dataset.title}`}
            onClick={() => setOpen(!open)}
            className="grid size-6 place-items-center rounded-sm hover:bg-tint"
          >
            <ChevronRight
              className={cn("size-4 transition-transform", open && "rotate-90")}
              aria-hidden
            />
          </button>
        </Td>
        <Td className="sm:min-w-64">
          <span className="font-medium">{dataset.title}</span>
          <span className="block font-mono text-xs text-ink-3">
            {pagePath(dataset.page_url)}
          </span>
        </Td>
        <Td className="hidden whitespace-nowrap md:table-cell">
          {dataset.category ? CATEGORY_NAMES[dataset.category] : "Unknown"}
        </Td>
        <Td className="hidden md:table-cell">
          {EXPECTED_NAMES[dataset.expected]}
        </Td>
        <Td>
          <Status status={testStatus(model, dataset)} />
        </Td>
      </tr>
      {open && (
        <tr>
          <td colSpan={5} className="bg-tint/40 px-4 py-4 sm:pl-12">
            <div className="grid max-w-2xl gap-4">
              <ValueList dataset={dataset} form={form} />
              <p className="text-sm text-ink-3">
                {dataset.source}. Values come from seed {dataset.seed}, so they
                can be made again.
              </p>
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  );
}
