import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { z } from "zod";
import { meQuery } from "~/features/auth/queries";
import { AccountPanel } from "~/features/settings/account-panel";
import { AuditLogPanel } from "~/features/settings/audit-log-panel";
import { capabilitiesQuery } from "~/features/settings/queries";
import { SetupPanel } from "~/features/settings/setup-panel";
import { UsersPanel } from "~/features/settings/users-panel";
import { workspacesQuery } from "~/features/workspaces/queries";
import { WorkspacesPanel } from "~/features/workspaces/workspaces-panel";
import { can } from "~/shared/ui/access";
import { Page, PageHeader } from "~/shared/ui/layout";
import { TabBar, tabStyle } from "~/shared/ui/tabs";

const TABS = {
  setup: "Setup",
  account: "Your account",
  workspaces: "Workspaces",
  people: "People",
  log: "Audit log",
};
type Tab = keyof typeof TABS;

export const Route = createFileRoute("/_app/settings")({
  validateSearch: z.object({
    tab: z
      .enum(Object.keys(TABS) as [Tab, ...Tab[]])
      .optional()
      .catch(undefined),
    workspace: z.string().optional().catch(undefined),
  }),
  loader: ({ context }) =>
    Promise.all([
      context.queryClient.ensureQueryData(capabilitiesQuery),
      context.queryClient.ensureQueryData(workspacesQuery),
    ]),
  head: () => ({ meta: [{ title: "Settings | BugPilot" }] }),
  component: SettingsPage,
});

function SettingsPage() {
  const { data: me } = useSuspenseQuery(meQuery);
  const search = Route.useSearch();
  const { data: workspaces } = useSuspenseQuery(workspacesQuery);
  const navigate = Route.useNavigate();
  const managed = workspaces.filter((item) => can(item.role, "manage"));
  // The API refuses these to everyone else too.
  const hidden: Partial<Record<Tab, boolean>> = {
    people: !me.operator,
    log: !me.operator && managed.length === 0,
  };
  const tabs = (Object.keys(TABS) as Tab[]).filter((key) => !hidden[key]);
  const tab = search.tab && tabs.includes(search.tab) ? search.tab : "setup";
  return (
    <Page>
      <PageHeader title="Settings" />
      {tabs.length > 1 && (
        <TabBar label="Settings">
          {tabs.map((key) => (
            <Link
              key={key}
              to="."
              search={{ tab: key === "setup" ? undefined : key }}
              aria-current={tab === key ? "page" : undefined}
              className={tabStyle(tab === key)}
            >
              {TABS[key]}
            </Link>
          ))}
        </TabBar>
      )}
      {tab === "setup" && <SetupPanel />}
      {tab === "account" && <AccountPanel />}
      {tab === "people" && <UsersPanel />}
      {tab === "workspaces" && (
        <WorkspacesPanel
          selected={search.workspace}
          onSelect={(workspace) =>
            navigate({ search: { tab: "workspaces", workspace } })
          }
        />
      )}
      {tab === "log" && (
        <AuditLogPanel workspaces={managed} operator={me.operator} />
      )}
    </Page>
  );
}
