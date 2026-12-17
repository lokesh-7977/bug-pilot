import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { FindingList } from "~/features/findings/finding-list";
import { FINDING_STATUSES, findingsQuery } from "~/features/findings/queries";
import { projectsQuery } from "~/features/projects/queries";
import { humanize } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Input, Select } from "~/shared/ui/field";
import { Page, PageHeader } from "~/shared/ui/layout";
import { SEVERITY_ORDER, type Severity, statusLook } from "~/shared/ui/status";

const CATEGORIES = [
  "functional",
  "form_validation",
  "api",
  "accessibility",
  "responsive",
  "runtime",
  "network",
  "links",
  "controls",
  "inputs",
  "performance",
  "search",
  "data",
];

const filter = z.object({
  project: z.string().optional().catch(undefined),
  status: z
    .enum(["open", "any", ...FINDING_STATUSES])
    .optional()
    .catch(undefined),
  severity: z
    .enum(SEVERITY_ORDER as [Severity, ...Severity[]])
    .optional()
    .catch(undefined),
  category: z.string().optional().catch(undefined),
  q: z.string().max(200).optional().catch(undefined),
});

/** Open findings are shown first. Closed ones are one filter away. */
const toFilters = ({
  project,
  status = "open",
  ...rest
}: z.infer<typeof filter>) => ({
  ...rest,
  project_id: project,
  ...(status === "open"
    ? { open_only: true }
    : status === "any"
      ? {}
      : { status }),
});

export const Route = createFileRoute("/_app/findings/")({
  validateSearch: filter,
  loaderDeps: ({ search }) => search,
  loader: ({ context, deps }) =>
    context.queryClient.ensureInfiniteQueryData(findingsQuery(toFilters(deps))),
  head: () => ({ meta: [{ title: "Findings | BugPilot" }] }),
  component: Findings,
});

function Findings() {
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  const { data: projects } = useQuery(projectsQuery);
  const filtered = Object.values(search).some(Boolean);
  const set = (key: keyof typeof search, value: string) =>
    navigate({
      search: (previous) => ({ ...previous, [key]: value || undefined }),
    });

  return (
    <Page>
      <PageHeader
        title="Findings"
        description="Verified means BugPilot saw it twice, the second time in a clean browser."
      />
      <div className="flex flex-wrap items-center gap-2">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            set("q", String(new FormData(event.currentTarget).get("q")).trim());
          }}
        >
          <Input
            key={search.q}
            name="q"
            type="search"
            aria-label="Find a finding"
            placeholder="Find"
            className="w-44"
            defaultValue={search.q}
          />
        </form>
        <Select
          aria-label="Project"
          className="w-48"
          value={search.project ?? ""}
          onChange={(event) => set("project", event.target.value)}
        >
          <option value="">All projects</option>
          {projects?.map((project) => (
            <option key={project.id} value={project.id}>
              {project.name}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Status"
          className="w-44"
          value={search.status ?? ""}
          onChange={(event) => set("status", event.target.value)}
        >
          <option value="">Open</option>
          <option value="any">Any status</option>
          {FINDING_STATUSES.map((status) => (
            <option key={status} value={status}>
              {statusLook(status).label}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Severity"
          className="w-40"
          value={search.severity ?? ""}
          onChange={(event) => set("severity", event.target.value)}
        >
          <option value="">Any severity</option>
          {SEVERITY_ORDER.map((severity) => (
            <option key={severity} value={severity}>
              {humanize(severity)}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Kind"
          className="w-44"
          value={search.category ?? ""}
          onChange={(event) => set("category", event.target.value)}
        >
          <option value="">Any kind</option>
          {CATEGORIES.map((category) => (
            <option key={category} value={category}>
              {humanize(category)}
            </option>
          ))}
        </Select>
        {filtered && (
          <Button tone="ghost" onClick={() => navigate({ search: {} })}>
            Clear filters
          </Button>
        )}
      </div>
      <FindingList filters={toFilters(search)} filtered={filtered} />
    </Page>
  );
}
