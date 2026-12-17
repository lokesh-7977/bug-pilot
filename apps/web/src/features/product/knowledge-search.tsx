import {
  keepPreviousData,
  queryOptions,
  useQuery,
} from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Input } from "~/shared/ui/field";
import { Notice, Panel, PanelHeader } from "~/shared/ui/layout";

type Match = Schemas["KnowledgeMatch"];

const KINDS: Record<string, string> = {
  document: "Document",
  requirement: "Requirement",
  api: "API",
  code: "Source code",
  screen: "Screen",
  finding: "Finding",
  fact: "Product knowledge",
};

const searchQuery = (project_id: string, q: string) =>
  queryOptions({
    queryKey: ["projects", project_id, "knowledge", "search", q],
    queryFn: () =>
      unwrap(
        api.GET("/projects/{project_id}/knowledge/search", {
          params: { path: { project_id }, query: { q } },
        }),
      ),
    enabled: q.length > 0,
    placeholderData: keepPreviousData,
  });

/** The same search that BugPilot uses when it plans tests, so a person can see what it would read. */
export function KnowledgeSearch({ projectId }: { projectId: string }) {
  const [asked, setAsked] = useState("");
  const found = useQuery(searchQuery(projectId, asked));
  return (
    <Panel>
      <PanelHeader
        title="Look something up"
        description="In documents, requirements, API, screens and findings. BugPilot reads the same passages when it plans tests with AI."
      />
      <form
        className="flex gap-2 p-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          setAsked(String(values.get("q")).trim());
        }}
      >
        <Input
          type="search"
          name="q"
          required
          maxLength={1000}
          aria-label="What to look up"
          placeholder="Who may approve a refund?"
        />
        <Button type="submit" pending={found.isFetching}>
          Search
        </Button>
      </form>
      {found.error && (
        <Notice tone="error" className="m-4 mt-0">
          {found.error.message}
        </Notice>
      )}
      {found.data?.reduced && (
        <Notice tone="warning" className="m-4 mt-0">
          The search by meaning is not available now. These passages were found
          by their words and names only.
        </Notice>
      )}
      {asked && found.data && !found.isPlaceholderData && (
        <ol>
          {found.data.results.length === 0 && (
            <li className="px-4 pb-6 text-ink-2">
              Nothing in this project answers it.
            </li>
          )}
          {found.data.results.map((item) => (
            <Passage key={item.id} projectId={projectId} match={item} />
          ))}
        </ol>
      )}
    </Panel>
  );
}

function Passage({ projectId, match }: { projectId: string; match: Match }) {
  const lines = match.line_start
    ? match.line_end && match.line_end !== match.line_start
      ? `, lines ${match.line_start} to ${match.line_end}`
      : `, line ${match.line_start}`
    : "";
  const where =
    match.kind === "document"
      ? `${match.source}${lines}`
      : match.ref || match.source;
  return (
    <li className="grid gap-1 border-t border-line px-4 py-3">
      <p className="text-sm text-ink-3 [overflow-wrap:anywhere]">
        {KINDS[match.kind] ?? match.kind}{" "}
        {match.kind === "finding" ? (
          <Link
            to="/findings/$findingId"
            params={{ findingId: match.ref }}
            className="underline underline-offset-4"
          >
            open it
          </Link>
        ) : match.kind === "requirement" ? (
          <Link
            to="/projects/$projectId"
            params={{ projectId }}
            search={{ tab: "requirements" }}
            className="underline underline-offset-4"
          >
            {where}
          </Link>
        ) : (
          where
        )}
        {match.version && `, version ${match.version.slice(0, 12)}`}
      </p>
      {match.title && match.kind === "document" && (
        <p className="font-medium">{match.title}</p>
      )}
      <p className="line-clamp-6 max-w-prose whitespace-pre-line [overflow-wrap:anywhere]">
        {match.content}
      </p>
    </li>
  );
}
