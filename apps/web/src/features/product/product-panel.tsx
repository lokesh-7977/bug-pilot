import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Download, Plus } from "lucide-react";
import { useState } from "react";
import { cn } from "~/shared/lib/cn";
import { plural } from "~/shared/lib/format";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Choice, Input } from "~/shared/ui/field";
import {
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
  Table,
  Td,
  Th,
} from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { subTabStyle } from "~/shared/ui/tabs";
import { Time } from "~/shared/ui/time";
import { AddFactDialog, FactDialog } from "./fact-dialog";
import { FactSummary } from "./fact-summary";
import { KnowledgeSearch } from "./knowledge-search";
import {
  current,
  exportUrl,
  type Fact,
  type FactKind,
  KINDS,
  productQuery,
  SOURCES,
  STATUSES,
} from "./queries";

type Shown = keyof typeof KINDS | "sources";

export function ProductPanel({ projectId }: { projectId: string }) {
  const [all, setAll] = useState(false);
  const product = useQuery(productQuery(projectId, all));
  const [kind, setKind] = useState<Shown | null>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  if (product.isPending) return <Skeleton className="h-96" />;
  if (product.error)
    return <Notice tone="error">{product.error.message}</Notice>;
  const facts = all ? product.data.facts : current(product.data.facts);
  const of = (wanted: FactKind) => facts.filter((item) => item.kind === wanted);
  const kinds = (Object.keys(KINDS) as (keyof typeof KINDS)[]).filter(
    (item) => of(item).length > 0,
  );
  const shown = kind ?? kinds[0] ?? "sources";
  const purpose = of("purpose")[0];
  const words = text.trim().toLowerCase();
  const rows =
    shown === "sources"
      ? []
      : of(shown).filter(
          (item) =>
            !words ||
            `${item.name} ${item.note} ${JSON.stringify(item.data)}`
              .toLowerCase()
              .includes(words),
        );

  return (
    <div className="grid gap-6">
      <Panel>
        <PanelHeader title="What BugPilot knows about this product">
          <div className="flex flex-wrap gap-2">
            <a
              href={exportUrl(projectId)}
              download
              className={buttonStyle({ tone: "ghost" })}
            >
              <Download aria-hidden />
              Download
            </a>
            <Button needs="write" onClick={() => setAdding(true)}>
              <Plus aria-hidden />
              Add
            </Button>
          </div>
        </PanelHeader>
        <div className="grid gap-1 p-4">
          {purpose ? (
            <>
              <p className="max-w-prose text-lg leading-relaxed">
                {purpose.name}
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <FactStatus fact={purpose} />
                <Button tone="ghost" onClick={() => setOpen(purpose.id)}>
                  Details
                </Button>
              </div>
            </>
          ) : (
            <p className="text-ink-2">
              Nobody has said yet what this product is for. Add a readme under
              Requirements, or type it in.
            </p>
          )}
        </div>
      </Panel>
      <div className="grid items-start gap-5 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <nav
          aria-label="Kinds of knowledge"
          className="flex gap-1 overflow-x-auto lg:grid"
        >
          {kinds.map((item) => (
            <button
              key={item}
              type="button"
              aria-pressed={shown === item}
              onClick={() => setKind(item)}
              className={cn(
                subTabStyle(shown === item),
                "flex items-center justify-between gap-3 text-left",
              )}
            >
              {KINDS[item].label}
              <span className="font-mono text-xs text-ink-3">
                {of(item).length}
              </span>
            </button>
          ))}
          <button
            type="button"
            aria-pressed={shown === "sources"}
            onClick={() => setKind("sources")}
            className={cn(
              subTabStyle(shown === "sources"),
              "flex items-center justify-between gap-3 text-left",
            )}
          >
            Sources
            <span className="font-mono text-xs text-ink-3">
              {product.data.sources.length}
            </span>
          </button>
        </nav>
        {shown === "sources" ? (
          <Sources sources={product.data.sources} />
        ) : (
          <Panel>
            <PanelHeader
              title={KINDS[shown].label}
              description={KINDS[shown].about}
            >
              <Input
                type="search"
                aria-label={`Search ${KINDS[shown].label.toLowerCase()}`}
                placeholder="Search"
                className="w-44"
                value={text}
                onChange={(event) => setText(event.target.value)}
              />
            </PanelHeader>
            {rows.length === 0 ? (
              <p className="px-4 py-10 text-center text-ink-2">
                Nothing matches.
              </p>
            ) : (
              <ul>
                {rows.map((item) => (
                  <li
                    key={item.id}
                    className="border-t border-line first:border-t-0"
                  >
                    <FactRow
                      fact={item}
                      projectId={projectId}
                      onOpen={() => setOpen(item.id)}
                    />
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        )}
      </div>
      <KnowledgeSearch projectId={projectId} />
      <Choice
        kind="checkbox"
        checked={all}
        onChange={(event) => setAll(event.target.checked)}
        label="Show hidden and old knowledge"
        hint="What people hid, and what no source says any more."
      />
      {open && (
        <FactDialog
          projectId={projectId}
          factId={open}
          onClose={() => setOpen(null)}
        />
      )}
      {adding && (
        <AddFactDialog projectId={projectId} onClose={() => setAdding(false)} />
      )}
    </div>
  );
}

const FactStatus = ({ fact }: { fact: Fact }) => (
  <span className="inline-flex items-center gap-1.5 text-sm text-ink-2">
    <StatusIcon status={STATUSES[fact.status].icon} />
    {STATUSES[fact.status].label}
  </span>
);

/** Where the app can answer an open question. */
const ANSWERS = {
  requirements: "Open requirements",
  source: "Open source code",
  tests: "Open tests",
  screens: "Open screens",
  map: "Open the app map",
  environments: "Open environments",
} as const;

function FactRow({
  fact,
  projectId,
  onOpen,
}: {
  fact: Fact;
  projectId: string;
  onOpen: () => void;
}) {
  const todo = fact.data.todo as keyof typeof ANSWERS | undefined;
  return (
    <div className="grid gap-x-6 gap-y-2 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_auto]">
      <div className="grid min-w-0 gap-1.5">
        <h3 className="font-medium leading-snug [overflow-wrap:anywhere]">
          {fact.kind === "rule" && fact.data.stated === true && (
            <span className="mr-2 font-mono text-sm font-normal text-ink-3">
              {fact.key}
            </span>
          )}
          {fact.name}
        </h3>
        <FactSummary fact={fact} />
        {fact.note && (
          <p className="border-l-2 border-line pl-3 text-ink-2">{fact.note}</p>
        )}
        <p className="text-sm text-ink-3 [overflow-wrap:anywhere]">
          {fact.sources
            .slice(0, 3)
            .map((item) => `${SOURCES[item.type]} ${item.ref}`)
            .join("; ")}
          {fact.sources.length > 3 &&
            ` and ${plural(fact.sources.length - 3, "more")}`}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2 sm:flex-col sm:items-end">
        <FactStatus fact={fact} />
        {todo && todo in ANSWERS ? (
          <Link
            to="/projects/$projectId"
            params={{ projectId }}
            search={{ tab: todo }}
            className={buttonStyle({ tone: "ghost" })}
          >
            {ANSWERS[todo]}
          </Link>
        ) : (
          <Button
            tone="ghost"
            aria-label={`Details of ${fact.name}`}
            onClick={onOpen}
          >
            Details
          </Button>
        )}
      </div>
    </div>
  );
}

function Sources({
  sources,
}: {
  sources: {
    type: string;
    name: string;
    version: string;
    at: string | null;
    claims: number;
  }[];
}) {
  return (
    <Panel>
      <PanelHeader
        title="Sources"
        description="Everything above is derived again when one of them changes."
      />
      {sources.length === 0 ? (
        <p className="px-4 py-10 text-center text-ink-2">
          None yet. Start a run, or add requirements or source code.
        </p>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Source</Th>
              <Th>Version</Th>
              <Th>Changed</Th>
              <Th className="text-right">Used by</Th>
            </tr>
          </thead>
          <tbody>
            {sources.map((item) => (
              <tr key={`${item.type} ${item.name}`}>
                <Td>
                  {item.name}
                  <span className="block text-sm text-ink-3">
                    {SOURCES[item.type as keyof typeof SOURCES]}
                  </span>
                </Td>
                <Td className="font-mono text-sm">
                  {item.version.slice(0, 12) || "Not known"}
                </Td>
                <Td>{item.at ? <Time value={item.at} /> : "Not known"}</Td>
                <Td className="text-right tabular-nums">{item.claims}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}
