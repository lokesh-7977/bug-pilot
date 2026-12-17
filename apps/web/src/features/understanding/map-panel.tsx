import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Map as MapIcon, Pencil } from "lucide-react";
import { type FormEvent, useMemo, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Allowed } from "~/shared/ui/access";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Input, Select } from "~/shared/ui/field";
import {
  EmptyState,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
} from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { toastError } from "~/shared/ui/toast";
import { CoverageRows } from "./coverage";
import { MakeTests } from "./make-tests";
import {
  type MapItem,
  mapQuery,
  PLACES,
  refreshProject,
  STATES,
} from "./queries";

const nameOf = (item: MapItem) =>
  item.kind === "endpoint"
    ? `${item.method === "ANY" ? "" : `${item.method} `}${item.path}`
    : item.title;

export function MapPanel({ projectId }: { projectId: string }) {
  const map = useQuery(mapQuery(projectId));
  const [text, setText] = useState("");
  const [state, setState] = useState("");
  const [showHidden, setShowHidden] = useState(false);
  const [editing, setEditing] = useState<MapItem | null>(null);

  const items = map.data?.items;
  const features = useMemo(() => {
    const words = text.trim().toLowerCase();
    const groups = new Map<string, MapItem[]>();
    for (const item of items ?? []) {
      if (item.hidden && !showHidden) continue;
      if (state && item.state !== state) continue;
      const about = `${item.feature} ${item.title} ${item.method} ${item.path}`;
      if (words && !about.toLowerCase().includes(words)) continue;
      groups.set(item.feature, [...(groups.get(item.feature) ?? []), item]);
    }
    return [...groups];
  }, [items, text, state, showHidden]);

  if (map.isPending) return <Skeleton className="h-72" />;
  if (map.error) return <Notice tone="error">{map.error.message}</Notice>;
  const hidden = map.data.items.filter((item) => item.hidden).length;

  return (
    <div className="grid gap-6">
      <Panel>
        <PanelHeader
          title="Coverage"
          description="Of everything BugPilot knows about this app. A page that only had automatic checks counts as not tested."
        />
        <CoverageRows map={map.data} />
      </Panel>
      <MakeTests projectId={projectId} />
      <Panel>
        <PanelHeader title="What the app consists of">
          {map.data.items.length > 0 && (
            <div className="flex flex-wrap gap-2">
              <Input
                type="search"
                aria-label="Search the app map"
                placeholder="Search"
                className="w-44"
                value={text}
                onChange={(event) => setText(event.target.value)}
              />
              <Select
                aria-label="Filter by result"
                className="w-40"
                value={state}
                onChange={(event) => setState(event.target.value)}
              >
                <option value="">Any result</option>
                {Object.entries(STATES).map(([key, { label }]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </Select>
            </div>
          )}
        </PanelHeader>
        {map.data.items.length === 0 ? (
          <EmptyState
            icon={MapIcon}
            title="Nothing known yet"
            action={
              <Allowed needs="run">
                <Link
                  to="/runs/new"
                  search={{ project: projectId }}
                  className={buttonStyle({ tone: "solid" })}
                >
                  Check the pages
                </Link>
              </Allowed>
            }
          >
            BugPilot learns the pages and forms from a run, and the API from a
            specification or from source code.
          </EmptyState>
        ) : features.length === 0 ? (
          <p className="px-4 py-10 text-center text-ink-2">Nothing matches.</p>
        ) : (
          features.map(([feature, rows]) => (
            <section
              key={feature}
              className="border-t border-line first-of-type:border-t-0"
            >
              <h3 className="px-4 pb-1 pt-4 font-medium">{feature}</h3>
              <ul className="pb-2">
                {rows.map((item) => (
                  <MapRow
                    key={item.key}
                    item={item}
                    onEdit={() => setEditing(item)}
                  />
                ))}
              </ul>
            </section>
          ))
        )}
        {hidden > 0 && (
          <div className="border-t border-line px-4 py-3">
            <Button tone="ghost" onClick={() => setShowHidden(!showHidden)}>
              {showHidden
                ? "Hide what does not count"
                : `Show ${plural(hidden, "part")} left out of coverage`}
            </Button>
          </div>
        )}
      </Panel>
      {editing && (
        <EditDialog
          projectId={projectId}
          item={editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

function EditDialog({
  projectId,
  item,
  onClose,
}: {
  projectId: string;
  item: MapItem;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.PATCH("/projects/{project_id}/map", {
          params: { path: { project_id: projectId } },
          body: {
            key: item.key,
            feature: String(values.get("feature")),
            hidden: values.get("hidden") === "on",
          },
        }),
      ),
    onSuccess: async () => {
      await refreshProject(client, projectId);
      onClose();
    },
    onError: toastError,
  });
  return (
    <Dialog open onOpenChange={onClose} title={nameOf(item)}>
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field
          label="Feature"
          hint="Groups the map. Leave it empty to use the address."
        >
          {(control) => (
            <Input
              {...control}
              name="feature"
              maxLength={120}
              defaultValue={item.feature}
            />
          )}
        </Field>
        <Choice
          kind="checkbox"
          name="hidden"
          defaultChecked={item.hidden}
          label="Leave it out of coverage"
          hint="For parts that need no test, such as a legal notice."
        />
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={save.isPending}>
            Save
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

function MapRow({ item, onEdit }: { item: MapItem; onEdit: () => void }) {
  const state = STATES[item.state];
  const findings = item.open_findings ?? 0;
  return (
    <li className="flex items-start gap-3 px-4 py-2 hover:bg-tint/50">
      <StatusIcon status={state.status} className="mt-0.5" />
      <details className="min-w-0 flex-1">
        <summary className="cursor-pointer list-none">
          <span
            className={
              item.kind === "endpoint" ? "break-all font-mono text-sm" : ""
            }
          >
            {nameOf(item)}
          </span>
          <span className="block break-words text-sm text-ink-3">
            {state.label}
            {item.kind !== "endpoint" && item.title !== item.path && (
              <>
                {item.kind === "form" ? ", form on " : ", "}
                <span className="font-mono">{item.path}</span>
              </>
            )}
            {item.kind === "endpoint" &&
              item.title !== item.path &&
              `, ${item.title}`}
            {findings > 0 && `, ${plural(findings, "open finding")}`}
          </span>
        </summary>
        <dl className="mt-2 grid gap-x-6 gap-y-1.5 border-l-2 border-line pl-3 text-sm sm:grid-cols-[6rem_minmax(0,1fr)]">
          <dt className="text-ink-3">Known from</dt>
          <dd>
            {item.places.map((place) => (
              <span
                key={`${place.source} ${place.detail}`}
                className="block break-all"
              >
                {PLACES[place.source]}:{" "}
                {place.run_id ? (
                  <Link
                    to="/runs/$runId"
                    params={{ runId: place.run_id }}
                    className="underline underline-offset-4"
                  >
                    open the run
                  </Link>
                ) : (
                  <span className="font-mono">{place.detail}</span>
                )}
              </span>
            ))}
          </dd>
          <dt className="text-ink-3">Tests</dt>
          <dd>
            {item.tests.length === 0
              ? "None"
              : item.tests.map((test) => (
                  <Link
                    key={test.id}
                    to="/tests/$testId"
                    params={{ testId: test.id }}
                    className="block underline underline-offset-4"
                  >
                    {test.title}
                    {test.status === "draft" && " (needs approval)"}
                  </Link>
                ))}
          </dd>
          {(item.fields?.length ?? 0) > 0 && (
            <>
              <dt className="text-ink-3">Fields</dt>
              <dd>{item.fields?.join(", ")}</dd>
            </>
          )}
        </dl>
      </details>
      <Button
        needs="write"
        tone="ghost"
        size="icon"
        aria-label={`Edit ${nameOf(item)}`}
        onClick={onEdit}
      >
        <Pencil aria-hidden />
      </Button>
    </li>
  );
}
