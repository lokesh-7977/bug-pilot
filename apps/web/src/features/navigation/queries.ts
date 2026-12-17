import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type Navigation = Schemas["NavigationView"];
export type Screen = Schemas["PlaceView"];
export type Way = Schemas["MoveView"];
export type Step = Schemas["StepView"];

const PAGE_SIZE = 60;

export const navigationQuery = (project_id: string) =>
  queryOptions({
    queryKey: ["projects", project_id, "navigation"],
    queryFn: () =>
      unwrap(
        api.GET("/projects/{project_id}/navigation", {
          params: { path: { project_id } },
        }),
      ),
  });

export const historyQuery = (project_id: string, run_id?: string) =>
  infiniteQueryOptions({
    queryKey: ["projects", project_id, "navigation", "history", run_id ?? ""],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/projects/{project_id}/navigation/history", {
          params: {
            path: { project_id },
            query: { run_id, before: pageParam, limit: PAGE_SIZE },
          },
        }),
      ),
    initialPageParam: undefined as number | undefined,
    // The server never splits the steps of one event, so a full page has this many or more.
    getNextPageParam: (page) => {
      const last = page[page.length - 1];
      return last && page.length >= PAGE_SIZE
        ? Number(last.id.split("-")[0])
        : undefined;
    },
  });

/** What a person calls a screen: the page, and what is open on it. */
export const nameOf = (screen: Screen) =>
  screen.opened.at(-1) ??
  (screen.heading || screen.title.split(/ [-|–] /)[0] || screen.route);

export const ACTIONS: Record<Way["action"], string> = {
  open_address: "Address opened",
  open_link: "Link",
  open_control: "Button or menu",
  enter: "Text typed",
};

export const WAY_STATES: Record<
  Way["status"],
  { label: string; status: string }
> = {
  validated: { label: "Works", status: "passed" },
  pending: { label: "Not tried yet", status: "queued" },
  failed: { label: "Did not work", status: "failed" },
  stale: { label: "Changed, has to be checked again", status: "stale" },
  blocked: { label: "Not possible now", status: "blocked" },
  excluded: { label: "Left out on purpose", status: "skipped" },
};

/** Seen, opened and tested are three different things, so each has its own words. */
export function stateOf(screen: Screen): { label: string; status: string } {
  if (screen.status === "stale")
    return { label: "Changed or gone", status: "stale" };
  if (screen.tested) return { label: "Tested", status: "passed" };
  return { label: "Opened, not tested", status: "not_run" };
}

/** Screens as cards and ways as lines. A way that nobody took yet is only drawn to a known screen. */
export function graphOf(screens: Screen[], ways: Way[]) {
  const shown = new Set(screens.map((item) => item.key));
  const taken = new Set<string>();
  const pairs: { source: string; target: string; taken: boolean }[] = [];
  for (const way of ways) {
    const target = way.target ?? way.expects;
    if (!target || !shown.has(way.source) || !shown.has(target)) continue;
    const done = way.status === "validated";
    if (done) taken.add(`${way.source} ${target}`);
    pairs.push({ source: way.source, target, taken: done });
  }
  pairs.sort((a, b) => Number(b.taken) - Number(a.taken));
  return {
    map: {
      pages: screens.map((item) => ({ url: item.key })),
      navigation: pairs.map((item) => [item.source, item.target]),
    },
    untried: (from: string, to: string) => !taken.has(`${from} ${to}`),
  };
}
