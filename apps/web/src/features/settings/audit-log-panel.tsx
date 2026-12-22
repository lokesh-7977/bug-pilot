import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { ScrollText } from "lucide-react";
import { type FormEvent, useState } from "react";
import { auditLogQuery, type Workspace } from "~/features/workspaces/queries";
import { humanize } from "~/shared/lib/format";
import { ROLES } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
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
import { Time } from "~/shared/ui/time";

const ACTIONS: Record<string, string> = {
  "project.create": "Added a project",
  "project.rename": "Renamed a project",
  "project.delete": "Deleted a project",
  "knowledge.delete": "Deleted a document",
  "session.create": "Saved a login",
  "session.delete": "Deleted a saved login",
  "document.import": "Added a document",
  "document.delete": "Deleted a document",
  "requirement.create": "Wrote a requirement",
  "requirement.update": "Changed a requirement",
  "requirement.delete": "Deleted a requirement",
  "requirement.accepted": "Accepted requirements",
  "requirement.rejected": "Rejected requirements",
  "source.analyse": "Read source code",
  "source.delete": "Removed source code",
  "map.edit": "Edited the app map",
  "plan.propose": "Made page tests",
  "plan.suggest": "Drafted tests with AI",
  "run.create": "Started a run",
  "finding.review": "Reviewed a finding",
  "approval.propose": "Proposed a GitHub issue",
  "approval.approved": "Approved a GitHub issue",
  "approval.rejected": "Rejected a GitHub issue",
  "approval.execute": "Created a GitHub issue",
  "approval.reconcile": "Checked a GitHub issue",
  "project.move": "Changed who can open a project",
  "run.export": "Exported results",
  "test.create": "Saved a test",
  "test.update": "Changed a test",
  "test.approved": "Approved a test",
  "test.rejected": "Rejected a test",
  "test.disabled": "Switched a test off",
  "test.draft": "Made a test a draft",
  "test.restore": "Restored an older test",
  "test.delete": "Deleted a test",
  "test.reset_pictures": "Forgot saved pictures",
  "environment.create": "Added an environment",
  "environment.update": "Changed an environment",
  "environment.delete": "Deleted an environment",
  "schedule.create": "Added a schedule",
  "schedule.update": "Changed a schedule",
  "schedule.delete": "Deleted a schedule",
  "workspace.create": "Created a workspace",
  "workspace.update": "Changed a workspace",
  "workspace.delete": "Deleted a workspace",
  "member.join": "Joined a workspace",
  "member.remove": "Removed a member or left",
  "member.withdraw_invitation": "Withdrew an invitation",
  ...Object.fromEntries(
    Object.entries(ROLES).flatMap(([key, role]) => [
      [`member.invite_${key}`, `Invited someone as ${role.name}`],
      [`member.make_${key}`, `Changed a role to ${role.name}`],
    ]),
  ),
  "user.sign_in": "Signed in",
  "user.create": "Added a person",
  "user.set_up": "Created the operator's account",
  "user.sign_out": "Signed out",
  "user.update": "Changed their name or email address",
  "user.change_password": "Changed their password",
  "user.set_password": "Chose a password with a link",
  "user.password_link": "Made a link to choose a password",
  "user.create_token": "Created a token for a tool",
  "user.delete_token": "Deleted a token for a tool",
  "connection.save": "Saved a connection",
  "connection.delete": "Removed a connection",
  "user.deactivate": "Turned off a person's access",
};

export function AuditLogPanel({
  workspaces,
  operator,
}: {
  workspaces: Workspace[];
  operator: boolean;
}) {
  const [workspace, setWorkspace] = useState(
    operator ? "" : (workspaces[0]?.id ?? ""),
  );
  const [search, setSearch] = useState("");
  const log = useInfiniteQuery({
    ...auditLogQuery(workspace, search),
    placeholderData: keepPreviousData,
  });
  const entries = log.data?.pages.flat() ?? [];
  return (
    <Panel className="max-w-4xl">
      <PanelHeader
        title="Audit log"
        description="Who changed what, and when."
      />
      <form
        className="flex flex-wrap gap-3 border-b border-line p-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          setSearch(String(values.get("q")).trim());
        }}
      >
        {workspaces.length + Number(operator) > 1 && (
          <Select
            aria-label="Workspace"
            className="w-full sm:w-56"
            value={workspace}
            onChange={(event) => setWorkspace(event.target.value)}
          >
            {operator && <option value="">Whole installation</option>}
            {workspaces.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </Select>
        )}
        <Input
          type="search"
          name="q"
          aria-label="Search the log"
          placeholder="Person, project or action"
          className="min-w-0 flex-1 sm:max-w-72"
          maxLength={100}
        />
        <Button type="submit">Search</Button>
      </form>
      {log.isPending ? (
        <Skeleton className="m-4 h-60" />
      ) : log.error ? (
        <Notice tone="error" className="m-4">
          {log.error.message}
        </Notice>
      ) : entries.length === 0 ? (
        <EmptyState
          icon={ScrollText}
          title={search ? "Nothing matches" : "Nothing recorded yet"}
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>When</Th>
              <Th>Who</Th>
              <Th>What</Th>
              <Th className="hidden md:table-cell">Project</Th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => (
              <tr key={entry.id}>
                <Td className="whitespace-nowrap text-ink-2">
                  <Time value={entry.created_at} />
                </Td>
                <Td>{entry.actor_name}</Td>
                <Td title={entry.resource}>
                  {ACTIONS[entry.action] ?? humanize(entry.action)}
                </Td>
                <Td className="hidden text-ink-2 md:table-cell">
                  {entry.project_name ||
                    (entry.project_id && "Deleted project")}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {log.hasNextPage && (
        <div className="border-t border-line p-3 text-center">
          <Button
            pending={log.isFetchingNextPage}
            onClick={() => log.fetchNextPage()}
          >
            Show older entries
          </Button>
        </div>
      )}
    </Panel>
  );
}
