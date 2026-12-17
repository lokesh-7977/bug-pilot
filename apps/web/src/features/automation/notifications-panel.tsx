import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Pencil, Plus, Send, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Input, Select } from "~/shared/ui/field";
import { EmptyState, Notice, Panel, Skeleton } from "~/shared/ui/layout";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";
import { type Channel, type ChannelInput, channelsQuery } from "./queries";

const KINDS: Record<Channel["kind"], string> = {
  slack: "Slack",
  webhook: "Webhook",
};

export function NotificationsPanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const channels = useQuery(channelsQuery(projectId));
  const [editing, setEditing] = useState<Channel | "new" | null>(null);
  const [removing, setRemoving] = useState<Channel | null>(null);
  const refresh = () =>
    client.invalidateQueries({ queryKey: channelsQuery(projectId).queryKey });
  const path = (id: string) => ({ params: { path: { channel_id: id } } });

  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/notifications/{channel_id}", path(id))),
    onSuccess: () => setRemoving(null),
    onError: toastError,
    onSettled: refresh,
  });
  const test = useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST("/notifications/{channel_id}/test", path(id))),
    onSuccess: () => toast("Test message is on its way"),
    onError: toastError,
    onSettled: refresh,
  });

  if (channels.isPending) return <Skeleton className="h-48" />;
  if (channels.error)
    return <Notice tone="error">{channels.error.message}</Notice>;
  const add = (
    <Button needs="configure" tone="solid" onClick={() => setEditing("new")}>
      <Plus aria-hidden />
      New notification
    </Button>
  );

  return (
    <div className="grid gap-4">
      {channels.data.length > 0 && (
        <div className="justify-self-end">{add}</div>
      )}
      <Panel>
        {channels.data.length === 0 ? (
          <EmptyState icon={Bell} title="No notifications yet" action={add}>
            Get a message in Slack, or in your own system, when a run ends.
          </EmptyState>
        ) : (
          <ul>
            {channels.data.map((item) => (
              <li
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-4 border-t border-line px-4 py-3 first:border-t-0"
              >
                <div className="grid min-w-0 gap-0.5">
                  <h2 className="font-medium">{item.name}</h2>
                  <p className="text-ink-2">
                    {KINDS[item.kind]} at {item.host}.{" "}
                    {item.enabled
                      ? item.when === "always"
                        ? "After every run"
                        : "Only when there are problems"
                      : "Switched off"}
                  </p>
                  {item.last_delivery && (
                    <p
                      className={
                        item.last_delivery.status === "sent"
                          ? "text-sm text-ink-3"
                          : "text-sm text-fail-ink"
                      }
                    >
                      {item.last_delivery.status === "sent" ? (
                        "Last message delivered "
                      ) : item.last_delivery.attempts === 0 ? (
                        "Message waiting "
                      ) : (
                        <>
                          {item.last_delivery.last_error}. Tried{" "}
                          {plural(item.last_delivery.attempts, "time")}{" "}
                        </>
                      )}
                      <Time value={item.last_delivery.created_at} relative />
                    </p>
                  )}
                </div>
                <div className="flex gap-2">
                  <Button
                    needs="configure"
                    tone="ghost"
                    size="icon"
                    aria-label={`Delete ${item.name}`}
                    onClick={() => setRemoving(item)}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                  <Button
                    needs="configure"
                    tone="ghost"
                    size="icon"
                    aria-label={`Edit ${item.name}`}
                    onClick={() => setEditing(item)}
                  >
                    <Pencil aria-hidden />
                  </Button>
                  <Button
                    needs="configure"
                    pending={test.isPending && test.variables === item.id}
                    onClick={() => test.mutate(item.id)}
                  >
                    <Send aria-hidden />
                    Send a test
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {editing && (
        <ChannelDialog
          projectId={projectId}
          channel={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Delete ${removing?.name}?`}
        description="No more messages are sent to it."
        action="Delete notification"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </div>
  );
}

function ChannelDialog({
  projectId,
  channel,
  onClose,
}: {
  projectId: string;
  channel?: Channel;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const [kind, setKind] = useState<Channel["kind"]>(channel?.kind ?? "slack");
  const save = useMutation({
    mutationFn: (values: FormData) => {
      const body: ChannelInput = {
        name: String(values.get("name")).trim(),
        kind,
        // Null keeps what is saved. Saved addresses are never sent to the browser.
        url: String(values.get("url")).trim() || null,
        secret: String(values.get("secret") ?? "") || null,
        when: String(values.get("when")) as Channel["when"],
        enabled: values.get("enabled") === "on",
      };
      return channel
        ? unwrap(
            api.PUT("/notifications/{channel_id}", {
              params: { path: { channel_id: channel.id } },
              body,
            }),
          )
        : unwrap(
            api.POST("/projects/{project_id}/notifications", {
              params: { path: { project_id: projectId } },
              body,
            }),
          );
    },
    onSuccess: async () => {
      await client.invalidateQueries({
        queryKey: channelsQuery(projectId).queryKey,
      });
      onClose();
    },
  });

  return (
    <Dialog
      open
      onOpenChange={onClose}
      title={channel ? "Edit notification" : "New notification"}
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name">
            {(control) => (
              <Input
                {...control}
                name="name"
                required
                maxLength={100}
                defaultValue={channel?.name}
                placeholder="Team channel"
              />
            )}
          </Field>
          <Field label="Kind">
            {(control) => (
              <Select
                {...control}
                value={kind}
                onChange={(event) =>
                  setKind(event.target.value as Channel["kind"])
                }
              >
                <option value="slack">Slack</option>
                <option value="webhook">Webhook</option>
              </Select>
            )}
          </Field>
        </div>
        <Field
          label={kind === "slack" ? "Incoming webhook address" : "Address"}
          hint="Stored encrypted and not shown again."
        >
          {(control) => (
            <Input
              {...control}
              name="url"
              type="url"
              required={!channel}
              autoComplete="off"
              placeholder={
                channel
                  ? `Saved, at ${channel.host}. Type to replace`
                  : kind === "slack"
                    ? "https://hooks.slack.com/services/..."
                    : "https://example.com/bugpilot"
              }
            />
          )}
        </Field>
        {kind === "webhook" && (
          <Field
            label="Signing secret (optional)"
            hint="Lets your system check that a message came from BugPilot."
          >
            {(control) => (
              <Input
                {...control}
                name="secret"
                type="password"
                autoComplete="new-password"
                placeholder={channel?.signed ? "Saved. Type to replace" : ""}
              />
            )}
          </Field>
        )}
        <Field label="Send a message">
          {(control) => (
            <Select
              {...control}
              name="when"
              defaultValue={channel?.when ?? "problems"}
            >
              <option value="problems">Only when there are problems</option>
              <option value="always">After every run</option>
            </Select>
          )}
        </Field>
        <Choice
          kind="checkbox"
          name="enabled"
          defaultChecked={channel?.enabled ?? true}
          label="Switched on"
        />
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={save.isPending}>
            Save notification
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
