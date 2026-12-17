import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { ROLES, type Role } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
import { CopyButton } from "~/shared/ui/copy-button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Field, Input, Select } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { invitationsQuery, inWorkspace, type Workspace } from "./queries";

/** Administrators cannot make owners. */
export const rolesFor = (own: Role) =>
  (Object.keys(ROLES) as Role[]).filter(
    (role) => own === "owner" || role !== "owner",
  );

export function InviteDialog({
  workspace,
  onClose,
}: {
  workspace: Workspace;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const [role, setRole] = useState<Role>("qa");
  const invite = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.POST("/workspaces/{workspace_id}/invitations", {
          ...inWorkspace(workspace.id),
          body: {
            role,
            note: String(values.get("note")),
            expires_in_days: Number(values.get("days")),
          },
        }),
      ),
    onSuccess: () =>
      client.invalidateQueries({
        queryKey: invitationsQuery(workspace.id).queryKey,
      }),
  });
  // After the # sign, because browsers never send that part to a server or into its logs.
  const link =
    invite.data && `${window.location.origin}/join#${invite.data.code}`;

  if (link)
    return (
      <Dialog
        open
        onOpenChange={onClose}
        title="Invitation link"
        description="Send it privately. Whoever opens it first can join. It cannot be shown again."
      >
        <div className="grid gap-4">
          <code className="select-all rounded-md bg-tint p-3 font-mono text-sm [overflow-wrap:anywhere]">
            {link}
          </code>
          <DialogActions>
            <Button onClick={onClose}>Done</Button>
            <CopyButton value={link} label="Copy link" />
          </DialogActions>
        </div>
      </Dialog>
    );
  return (
    <Dialog
      open
      onOpenChange={onClose}
      title={`Invite someone to ${workspace.name}`}
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          invite.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field
          label="For whom (optional)"
          hint="Only administrators and owners see this."
        >
          {(control) => <Input {...control} name="note" maxLength={200} />}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Role" hint={ROLES[role].about}>
            {(control) => (
              <Select
                {...control}
                value={role}
                onChange={(event) => setRole(event.target.value as Role)}
              >
                {rolesFor(workspace.role).map((key) => (
                  <option key={key} value={key}>
                    {ROLES[key].name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Link works for (days)">
            {(control) => (
              <Input
                {...control}
                name="days"
                type="number"
                min={1}
                max={30}
                required
                defaultValue={7}
              />
            )}
          </Field>
        </div>
        {invite.error && <Notice tone="error">{invite.error.message}</Notice>}
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={invite.isPending}>
            Make link
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
