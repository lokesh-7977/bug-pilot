import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Waypoints } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { MapCanvas } from "~/features/runs/map-canvas";
import { layoutPages, NODE } from "~/features/runs/page-graph";
import { api, unwrap } from "~/shared/api/client";
import { cn } from "~/shared/lib/cn";
import { formatNumber, plural } from "~/shared/lib/format";
import { Allowed } from "~/shared/ui/access";
import { Button, buttonStyle } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Input, Select } from "~/shared/ui/field";
import {
  EmptyState,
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
import { toastError } from "~/shared/ui/toast";
import { NavigationHistory } from "./navigation-history";
import {
  ACTIONS,
  graphOf,
  nameOf,
  navigationQuery,
  type Screen,
  stateOf,
  WAY_STATES,
  type Way,
} from "./queries";

const VIEWS = { map: "Map", table: "Table", history: "History" } as const;

export function NavigationPanel({ projectId }: { projectId: string }) {
  const known = useQuery(navigationQuery(projectId));
  const [view, setView] = useState<keyof typeof VIEWS>("map");
  const [text, setText] = useState("");
  const [role, setRole] = useState("");
  const [state, setState] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const screens = useMemo(() => {
    const words = text.trim().toLowerCase();
    return (known.data?.places ?? []).filter(
      (item) =>
        (!role || item.role === role) &&
        (!state || stateOf(item).label === state) &&
        (!words ||
          `${nameOf(item)} ${item.route} ${item.title} ${item.workflows}`
            .toLowerCase()
            .includes(words)),
    );
  }, [known.data, text, role, state]);

  if (known.isPending) return <Skeleton className="h-96" />;
  if (known.error) return <Notice tone="error">{known.error.message}</Notice>;
  const { places, moves, counts, roles, versions } = known.data;
  if (places.length === 0)
    return (
      <Panel>
        <EmptyState
          icon={Waypoints}
          title="No screens remembered yet"
          action={
            <Allowed needs="run">
              <Link
                to="/runs/new"
                search={{ project: projectId }}
                className={buttonStyle({ tone: "solid" })}
              >
                New run
              </Link>
            </Allowed>
          }
        >
          A full website test remembers each screen it opens and how it got
          there. The next run starts with the screens nobody opened yet.
        </EmptyState>
      </Panel>
    );
  const chosen = places.find((item) => item.key === selected);
  const total = (key: string) => counts[key] ?? 0;

  return (
    <div className="grid gap-6">
      <Panel>
        <PanelHeader
          title="Screens"
          description="A screen is a page, or a page with a window open on it. Opening a screen is not a test of it."
        >
          <ForgetButton projectId={projectId} />
        </PanelHeader>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-4 p-4 sm:grid-cols-3 lg:grid-cols-6">
          <Count label="Screens opened" value={total("places")} />
          <Count label="Screens tested" value={total("tested")} />
          <Count label="Ways that work" value={total("moves_validated")} />
          <Count label="Not tried yet" value={total("moves_pending")} />
          <Count
            label="Left out or blocked"
            value={total("moves_excluded") + total("moves_blocked")}
          />
          <Count
            label="To check again"
            value={total("stale_places") + total("moves_stale")}
          />
        </dl>
        {versions.length > 0 && (
          <p className="border-t border-line px-4 py-3 text-sm text-ink-3">
            Seen in {plural(versions.length, "version")} of the source code. The
            latest run used{" "}
            <span className="font-mono">
              {versions.at(-1)?.slice(0, 12) ?? ""}
            </span>
            .
          </p>
        )}
      </Panel>
      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
          <fieldset className="flex gap-1">
            <legend className="sr-only">How to show the screens</legend>
            {Object.entries(VIEWS).map(([key, label]) => (
              <button
                key={key}
                type="button"
                aria-pressed={view === key}
                className={subTabStyle(view === key)}
                onClick={() => setView(key as keyof typeof VIEWS)}
              >
                {label}
              </button>
            ))}
          </fieldset>
          {view !== "history" && (
            <div className="flex flex-wrap gap-2">
              <Input
                type="search"
                aria-label="Search screens"
                placeholder="Search"
                className="w-44"
                value={text}
                onChange={(event) => setText(event.target.value)}
              />
              <Select
                aria-label="Filter by state"
                className="w-44"
                value={state}
                onChange={(event) => setState(event.target.value)}
              >
                <option value="">Any state</option>
                {["Tested", "Opened, not tested", "Changed or gone"].map(
                  (label) => (
                    <option key={label}>{label}</option>
                  ),
                )}
              </Select>
              {roles.length > 1 && (
                <Select
                  aria-label="Filter by who was signed in"
                  className="w-44"
                  value={role}
                  onChange={(event) => setRole(event.target.value)}
                >
                  <option value="">Everybody</option>
                  {roles.map((item) => (
                    <option key={item} value={item}>
                      {item === "visitor" ? "Not signed in" : "Signed in"}
                    </option>
                  ))}
                </Select>
              )}
            </div>
          )}
        </div>
        {view === "history" ? (
          <NavigationHistory projectId={projectId} />
        ) : screens.length === 0 ? (
          <p className="px-4 py-10 text-center text-ink-2">Nothing matches.</p>
        ) : view === "map" ? (
          <div className="h-[34rem] overflow-hidden rounded-b-lg">
            <ScreenMap
              screens={screens}
              ways={moves}
              selected={selected}
              onSelect={setSelected}
            />
          </div>
        ) : (
          <ScreenTable
            screens={screens}
            ways={moves}
            selected={selected}
            onSelect={setSelected}
          />
        )}
      </Panel>
      {chosen && view !== "history" && (
        <ScreenDetail screen={chosen} screens={places} ways={moves} />
      )}
    </div>
  );
}

const Count = ({ label, value }: { label: string; value: number }) => (
  <div className="grid gap-0.5">
    <dt className="text-sm text-ink-3">{label}</dt>
    <dd className="text-xl tabular-nums">{formatNumber(value)}</dd>
  </div>
);

type Choosing = {
  screens: Screen[];
  ways: Way[];
  selected: string | null;
  onSelect: (key: string | null) => void;
};

function ScreenMap({ screens, ways, selected, onSelect }: Choosing) {
  const { graph, untried } = useMemo(() => {
    const { map, untried } = graphOf(screens, ways);
    return { graph: layoutPages(map), untried };
  }, [screens, ways]);
  const byKey = new Map(screens.map((item) => [item.key, item]));
  return (
    <MapCanvas
      graph={graph}
      label="Map of the screens and the ways between them"
      dashed={untried}
    >
      <ul>
        {graph.nodes.map((node) => {
          const screen = byKey.get(node.url);
          if (!screen) return null;
          const active = selected === screen.key;
          return (
            <li
              key={node.url}
              className="absolute"
              style={{ left: node.x, top: node.y + 24, width: NODE.width }}
            >
              <button
                type="button"
                aria-pressed={active}
                onClick={() => onSelect(active ? null : screen.key)}
                className={cn(
                  "grid h-[102px] w-full content-between rounded-md border bg-surface p-3 text-left transition-shadow hover:shadow-floating",
                  active
                    ? "border-ink shadow-[0_0_0_1px_var(--ink)]"
                    : "border-line-strong",
                )}
              >
                <span className="min-w-0">
                  <span className="line-clamp-2 font-medium leading-snug">
                    {nameOf(screen)}
                  </span>
                  <span className="block truncate font-mono text-xs text-ink-3">
                    {screen.route}
                  </span>
                </span>
                <StateLabel {...stateOf(screen)} />
              </button>
            </li>
          );
        })}
      </ul>
    </MapCanvas>
  );
}

const StateLabel = ({ label, status }: { label: string; status: string }) => (
  <span className="inline-flex items-center gap-1.5 text-sm text-ink-2">
    <StatusIcon status={status} />
    {label}
  </span>
);

function ScreenTable({ screens, ways, selected, onSelect }: Choosing) {
  const open = new Map<string, number>();
  for (const way of ways)
    if (way.status === "pending")
      open.set(way.source, (open.get(way.source) ?? 0) + 1);
  return (
    <Table>
      <thead>
        <tr>
          <Th>Screen</Th>
          <Th>State</Th>
          <Th>Opened by</Th>
          <Th className="text-right">Runs that opened it</Th>
          <Th className="text-right">Not tried yet</Th>
        </tr>
      </thead>
      <tbody>
        {screens.map((screen) => (
          <tr
            key={screen.key}
            className={cn(selected === screen.key && "bg-tint/60")}
          >
            <Td>
              <button
                type="button"
                aria-pressed={selected === screen.key}
                onClick={() =>
                  onSelect(selected === screen.key ? null : screen.key)
                }
                className="text-left underline-offset-4 hover:underline"
              >
                {nameOf(screen)}
              </button>
              <span className="block font-mono text-xs text-ink-3">
                {[screen.route, ...screen.opened].join(" › ")}
              </span>
            </Td>
            <Td>
              <StateLabel {...stateOf(screen)} />
            </Td>
            <Td>{screen.role === "visitor" ? "Visitor" : "Signed-in user"}</Td>
            <Td className="text-right tabular-nums">{screen.visits}</Td>
            <Td className="text-right tabular-nums">
              {open.get(screen.key) ?? 0}
            </Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function ScreenDetail({
  screen,
  screens,
  ways,
}: {
  screen: Screen;
  screens: Screen[];
  ways: Way[];
}) {
  const names = new Map(screens.map((item) => [item.key, nameOf(item)]));
  const out = ways.filter((way) => way.source === screen.key);
  const into = ways.filter(
    (way) => way.target === screen.key && way.status === "validated",
  );
  return (
    <Panel>
      <PanelHeader
        title={nameOf(screen)}
        description={[screen.route, ...screen.opened].join(" › ")}
      >
        <StateLabel {...stateOf(screen)} />
      </PanelHeader>
      <div className="grid gap-5 p-4">
        <dl className="grid gap-4 sm:grid-cols-3">
          <Fact label="Tested by">
            {screen.workflows.length
              ? screen.workflows.join(", ")
              : "No workflow yet"}
          </Fact>
          <Fact label="Ways that lead here">
            {into.length
              ? [
                  ...new Set(
                    into.map((way) =>
                      names.has(way.source)
                        ? `${names.get(way.source)}, ${way.name || ACTIONS[way.action]}`
                        : "Its address",
                    ),
                  ),
                ].join("; ")
              : "None that worked"}
          </Fact>
          <Fact label="Last opened">
            <Link
              to="/runs/$runId"
              params={{ runId: screen.last_run_id }}
              className="underline underline-offset-4"
            >
              Open the run
            </Link>
          </Fact>
        </dl>
        <section>
          <h3 className="mb-1 font-medium">What can be done here</h3>
          {out.length === 0 ? (
            <p className="text-ink-2">
              Nothing was found that leads to another screen.
            </p>
          ) : (
            <ul>
              {out.map((way) => (
                <li
                  key={way.key}
                  className="grid gap-x-4 border-t border-line py-2 first:border-t-0 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_15rem]"
                >
                  <span className="min-w-0 [overflow-wrap:anywhere]">
                    {way.name || way.expected}
                    <span className="block text-sm text-ink-3">
                      {ACTIONS[way.action]}
                      {way.effect === "write" && ", tried to save something"}
                    </span>
                  </span>
                  <span className="min-w-0 text-ink-2 [overflow-wrap:anywhere]">
                    {way.target
                      ? names.get(way.target)
                      : way.reason ||
                        (way.expects
                          ? `Probably ${names.get(way.expects)}`
                          : way.expected)}
                  </span>
                  <StateLabel {...WAY_STATES[way.status]} />
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </Panel>
  );
}

const Fact = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="grid content-start gap-0.5">
    <dt className="text-sm text-ink-3">{label}</dt>
    <dd className="[overflow-wrap:anywhere]">{children}</dd>
  </div>
);

function ForgetButton({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);
  const forget = useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/projects/{project_id}/navigation", {
          params: { path: { project_id: projectId } },
        }),
      ),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["projects", projectId] });
      setAsking(false);
    },
    onError: toastError,
  });
  return (
    <>
      <Button needs="write" tone="ghost" onClick={() => setAsking(true)}>
        Forget all
      </Button>
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title="Forget all screens of this project?"
        description="The next run has to find every screen again. Reports, findings and the history of steps stay."
        action="Forget all"
        pending={forget.isPending}
        onConfirm={() => forget.mutate()}
      />
    </>
  );
}
