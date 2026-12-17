import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { meQuery } from "~/features/auth/queries";
import { api, unwrap } from "~/shared/api/client";
import { can, ROLES, type Role } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Field, Input, Select } from "~/shared/ui/field";
import {
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
  Table,
  Td,
  Th,
} from "~/shared/ui/layout";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";
import { InviteDialog, rolesFor } from "./invite-dialog";
import {
  type Invitation,
  invitationsQuery,
  inWorkspace,
  type Member,
  membersQuery,
  refreshAccess,
  type Workspace,
} from "./queries";

export function WorkspaceDetail({
  workspace,
  onGone,
}: {
  workspace: Workspace;
  onGone: () => void | Promise<void>;
}) {
  const manages = can(workspace.role, "manage");
  return (
    <>
      <Members workspace={workspace} manages={manages} onGone={onGone} />
      {manages && <Invitations workspace={workspace} />}
      <Limits workspace={workspace} />
      {workspace.role === "owner" && (
        <DeleteWorkspace workspace={workspace} onGone={onGone} />
      )}
    </>
  );
}

function Members({
  workspace,
  manages,
  onGone,
}: {
  workspace: Workspace;
  manages: boolean;
  onGone: () => void | Promise<void>;
}) {
  const client = useQueryClient();
  const { data: me } = useQuery(meQuery);
  const members = useQuery(membersQuery(workspace.id));
  const [removing, setRemoving] = useState<Member | null>(null);
  const leaving = removing !== null && removing.user_id === me?.id;
  const path = (user_id: string) => ({
    params: { path: { workspace_id: workspace.id, user_id } },
  });

  const change = useMutation({
    mutationFn: ({ member, role }: { member: Member; role: Role }) =>
      unwrap(
        api.PATCH("/workspaces/{workspace_id}/members/{user_id}", {
          ...path(member.user_id),
          body: { role },
        }),
      ),
    onSuccess: (_, { member, role }) =>
      toast(`${member.name} is now ${ROLES[role].name}`),
    onError: toastError,
    onSettled: () => refreshAccess(client),
  });
  const remove = useMutation({
    mutationFn: (member: Member) =>
      unwrap(
        api.DELETE(
          "/workspaces/{workspace_id}/members/{user_id}",
          path(member.user_id),
        ),
      ),
    onSuccess: async (_, member) => {
      setRemoving(null);
      if (member.user_id === me?.id) {
        toast(`You left ${workspace.name}`);
        await onGone();
      } else toast(`${member.name} was removed from ${workspace.name}`);
      await refreshAccess(client);
    },
    onError: (error) => {
      setRemoving(null);
      toastError(error);
    },
  });

  return (
    <Panel>
      <PanelHeader title={`Members of ${workspace.name}`} />
      {members.isPending ? (
        <Skeleton className="m-4 h-24" />
      ) : members.error ? (
        <Notice tone="error" className="m-4">
          {members.error.message}
        </Notice>
      ) : members.data.length === 0 ? (
        <p className="p-4 text-ink-2">
          No members yet. Invite someone as owner to hand this workspace over.
        </p>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Role</Th>
              <Th>
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {members.data.map((member) => {
              // Only owners may change owners.
              const editable =
                manages &&
                (workspace.role === "owner" || member.role !== "owner");
              const self = member.user_id === me?.id;
              return (
                <tr key={member.user_id}>
                  <Td>
                    <span className="font-medium">{member.name}</span>
                    {self && <span className="text-ink-3"> (you)</span>}
                    {!member.active && (
                      <span className="text-ink-3"> (cannot sign in)</span>
                    )}
                  </Td>
                  <Td className="py-1.5">
                    {editable ? (
                      <Select
                        aria-label={`Role of ${member.name}`}
                        className="w-40"
                        value={member.role}
                        disabled={change.isPending}
                        onChange={(event) =>
                          change.mutate({
                            member,
                            role: event.target.value as Role,
                          })
                        }
                      >
                        {rolesFor(workspace.role).map((role) => (
                          <option key={role} value={role}>
                            {ROLES[role].name}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      ROLES[member.role].name
                    )}
                  </Td>
                  <Td className="py-1.5 text-right">
                    {(editable || self) && (
                      <Button
                        size="sm"
                        tone="ghost"
                        onClick={() => setRemoving(member)}
                      >
                        {self ? "Leave" : "Remove"}
                      </Button>
                    )}
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}
      <dl className="grid gap-x-6 gap-y-1 border-t border-line p-4 text-sm sm:grid-cols-[9rem_1fr]">
        {Object.values(ROLES).map((role) => (
          <div key={role.name} className="contents">
            <dt className="font-medium">{role.name}</dt>
            <dd className="text-ink-2">{role.about}</dd>
          </div>
        ))}
      </dl>
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={
          leaving
            ? `Leave ${workspace.name}?`
            : `Remove ${removing?.name ?? ""}?`
        }
        description={
          leaving
            ? "You can no longer open its projects. Someone has to invite you again."
            : "They can no longer open the projects of this workspace. What they did stays."
        }
        action={leaving ? "Leave workspace" : "Remove member"}
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </Panel>
  );
}

function Invitations({ workspace }: { workspace: Workspace }) {
  const client = useQueryClient();
  const query = invitationsQuery(workspace.id);
  const invitations = useQuery(query);
  const [inviting, setInviting] = useState(false);
  const withdraw = useMutation({
    mutationFn: (item: Invitation) =>
      unwrap(
        api.DELETE("/workspaces/{workspace_id}/invitations/{invitation_id}", {
          params: {
            path: { workspace_id: workspace.id, invitation_id: item.id },
          },
        }),
      ),
    onSuccess: () => toast("Invitation withdrawn"),
    onError: toastError,
    onSettled: () => client.invalidateQueries({ queryKey: query.queryKey }),
  });
  return (
    <Panel>
      <PanelHeader
        title="Open invitations"
        description="Each link lets one person join once."
      >
        <Button onClick={() => setInviting(true)}>
          <Plus aria-hidden />
          Invite someone
        </Button>
      </PanelHeader>
      {invitations.error ? (
        <Notice tone="error" className="m-4">
          {invitations.error.message}
        </Notice>
      ) : invitations.data?.length ? (
        <ul>
          {invitations.data.map((item) => (
            <li
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-2.5 first:border-t-0"
            >
              <span>
                {item.note || "No note"}
                <span className="text-ink-3">
                  , {ROLES[item.role].name}, works until{" "}
                  <Time value={item.expires_at} />
                </span>
              </span>
              <Button
                size="sm"
                tone="ghost"
                pending={
                  withdraw.isPending && withdraw.variables.id === item.id
                }
                onClick={() => withdraw.mutate(item)}
              >
                Withdraw
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="p-4 text-ink-2">Nobody is invited right now.</p>
      )}
      {inviting && (
        <InviteDialog
          workspace={workspace}
          onClose={() => setInviting(false)}
        />
      )}
    </Panel>
  );
}

const dollars = (value: number) => `$${value.toFixed(2)}`;

function Limits({ workspace }: { workspace: Workspace }) {
  const client = useQueryClient();
  const { data: me } = useQuery(meQuery);
  const save = useMutation({
    mutationFn: (values: FormData) => {
      const money = String(values.get("money")).trim();
      return unwrap(
        api.PATCH("/workspaces/{workspace_id}", {
          ...inWorkspace(workspace.id),
          body: {
            max_active_runs: Number(values.get("runs")),
            monthly_ai_usd: money ? Number(money) : null,
          },
        }),
      );
    },
    onSuccess: async () => {
      toast("Limits saved");
      await refreshAccess(client);
    },
  });
  const limit =
    workspace.monthly_ai_usd === null
      ? ""
      : ` of ${dollars(workspace.monthly_ai_usd)}`;
  return (
    <Panel>
      <PanelHeader
        title="Limits"
        description={`${dollars(workspace.spent_this_month_usd)}${limit} spent on AI this month. Active runs count with their whole limit.`}
      />
      {me?.operator ? (
        <form
          className="grid gap-4 p-4"
          onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            save.mutate(new FormData(event.currentTarget));
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Runs at the same time">
              {(control) => (
                <Input
                  {...control}
                  name="runs"
                  type="number"
                  min={1}
                  max={100}
                  required
                  defaultValue={workspace.max_active_runs}
                />
              )}
            </Field>
            <Field
              label="AI costs per month in US dollars"
              hint="Empty means that only the limit of each run applies."
            >
              {(control) => (
                <Input
                  {...control}
                  name="money"
                  type="number"
                  min={0}
                  step="0.01"
                  defaultValue={workspace.monthly_ai_usd ?? ""}
                />
              )}
            </Field>
          </div>
          {save.error && <Notice tone="error">{save.error.message}</Notice>}
          <Button
            type="submit"
            className="justify-self-start"
            pending={save.isPending}
          >
            Save limits
          </Button>
        </form>
      ) : (
        <p className="p-4 text-ink-2">
          Up to {workspace.max_active_runs} runs at the same time. Only the
          person who runs this installation can change the limits.
        </p>
      )}
    </Panel>
  );
}

function DeleteWorkspace({
  workspace,
  onGone,
}: {
  workspace: Workspace;
  onGone: () => void | Promise<void>;
}) {
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);
  const remove = useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/workspaces/{workspace_id}", inWorkspace(workspace.id)),
      ),
    onSuccess: async () => {
      toast(`Deleted ${workspace.name}`);
      await onGone();
      await refreshAccess(client);
    },
    onError: (error) => {
      setAsking(false);
      toastError(error);
    },
  });
  return (
    <Panel>
      <PanelHeader title="Delete this workspace" />
      <div className="grid gap-4 p-4">
        <p className="text-ink-2">
          Members lose access at once. Move or delete its projects first.
        </p>
        <Button
          tone="danger"
          className="justify-self-start"
          disabled={workspace.projects > 0}
          onClick={() => setAsking(true)}
        >
          Delete workspace
        </Button>
      </div>
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title={`Delete ${workspace.name}?`}
        description="Its members and open invitations are removed for good."
        action="Delete workspace"
        pending={remove.isPending}
        onConfirm={() => remove.mutate()}
      />
    </Panel>
  );
}
