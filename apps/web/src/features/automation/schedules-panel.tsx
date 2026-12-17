import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { CalendarClock, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { refreshRuns } from "~/features/runs/queries";
import { environmentsQuery, suitesQuery } from "~/features/tests/queries";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Input, Select } from "~/shared/ui/field";
import { EmptyState, Notice, Panel, Skeleton } from "~/shared/ui/layout";
import { statusLook } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { toastError } from "~/shared/ui/toast";
import {
  DAYS,
  type Rhythm,
  readCron,
  type Schedule,
  type ScheduleInput,
  schedulesQuery,
  writeCron,
} from "./queries";

export function SchedulesPanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const schedules = useQuery(schedulesQuery(projectId));
  const suites = useQuery(suitesQuery(projectId));
  const [editing, setEditing] = useState<Schedule | "new" | null>(null);
  const [removing, setRemoving] = useState<Schedule | null>(null);
  const refresh = () =>
    client.invalidateQueries({ queryKey: schedulesQuery(projectId).queryKey });

  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/schedules/{schedule_id}", {
          params: { path: { schedule_id: id } },
        }),
      ),
    onSuccess: () => setRemoving(null),
    onError: toastError,
    onSettled: refresh,
  });
  const start = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.POST("/schedules/{schedule_id}/run", {
          params: { path: { schedule_id: id } },
        }),
      ),
    onSuccess: async ({ run_id }) => {
      await Promise.all([refreshRuns(client), refresh()]);
      await navigate({ to: "/runs/$runId", params: { runId: run_id } });
    },
    onError: toastError,
  });

  if (schedules.isPending) return <Skeleton className="h-48" />;
  if (schedules.error)
    return <Notice tone="error">{schedules.error.message}</Notice>;
  const add = (
    <Button needs="configure" tone="solid" onClick={() => setEditing("new")}>
      <Plus aria-hidden />
      New schedule
    </Button>
  );
  const subject = (item: Schedule) =>
    item.kind === "pages"
      ? "Page checks"
      : item.suite_id
        ? `Suite ${suites.data?.find((suite) => suite.id === item.suite_id)?.name ?? ""}`
        : "All approved tests";

  return (
    <div className="grid gap-4">
      {schedules.data.length > 0 && (
        <div className="justify-self-end">{add}</div>
      )}
      <Panel>
        {schedules.data.length === 0 ? (
          <EmptyState
            icon={CalendarClock}
            title="No schedules yet"
            action={add}
          >
            Let BugPilot run your tests every night, so you know before your
            users do.
          </EmptyState>
        ) : (
          <ul>
            {schedules.data.map((item) => (
              <li
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-4 border-t border-line px-4 py-3 first:border-t-0"
              >
                <div className="grid min-w-0 gap-0.5">
                  <h2 className="font-medium">{item.name}</h2>
                  <p className="text-ink-2">
                    {subject(item)}. {readCron(item.cron).words} (
                    {item.timezone})
                  </p>
                  <p className="text-sm text-ink-3">
                    {item.enabled ? (
                      <>
                        Next: <Time value={item.next_run_at} />
                      </>
                    ) : (
                      "Switched off"
                    )}
                    {item.last_run_id && item.last_run_status && (
                      <>
                        {". "}
                        <Link
                          to="/runs/$runId"
                          params={{ runId: item.last_run_id }}
                          className="underline underline-offset-4 hover:text-ink"
                        >
                          Last run
                        </Link>
                        : {statusLook(item.last_run_status).label.toLowerCase()}
                      </>
                    )}
                  </p>
                  {item.note && (
                    <p className="text-sm text-fail-ink">{item.note}</p>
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
                    needs="run"
                    pending={start.isPending && start.variables === item.id}
                    onClick={() => start.mutate(item.id)}
                  >
                    <Play aria-hidden />
                    Run now
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {editing && (
        <ScheduleDialog
          projectId={projectId}
          schedule={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Delete ${removing?.name}?`}
        description="Runs it started stay."
        action="Delete schedule"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </div>
  );
}

function ScheduleDialog({
  projectId,
  schedule,
  onClose,
}: {
  projectId: string;
  schedule?: Schedule;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const { data: suites } = useQuery(suitesQuery(projectId));
  const { data: environments } = useQuery(environmentsQuery(projectId));
  const known = readCron(schedule?.cron ?? "0 6 * * *");
  const [rhythm, setRhythm] = useState<Rhythm>(known.rhythm);
  const [kind, setKind] = useState<ScheduleInput["kind"]>(
    schedule?.kind ?? "tests",
  );
  const [environmentId, setEnvironmentId] = useState(
    schedule?.environment_id ?? "",
  );
  const environment = environments?.find((item) => item.id === environmentId);
  const here = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const zones = Intl.supportedValuesOf("timeZone");
  const zone = schedule?.timezone ?? here;

  const save = useMutation({
    mutationFn: (values: FormData) => {
      const text = (name: string) => String(values.get(name) ?? "");
      const body: ScheduleInput = {
        name: text("name").trim(),
        cron: writeCron({
          rhythm,
          time: text("time") || "06:00",
          day: text("day"),
          hours: text("hours"),
          cron: text("cron"),
        }),
        timezone: text("timezone"),
        kind,
        suite_id: (kind === "tests" && text("suite")) || null,
        environment_id: (kind === "tests" && environmentId) || null,
        allow_writes:
          kind === "tests" &&
          values.get("writes") === "on" &&
          environment?.allow_writes !== false,
        concurrency: schedule?.concurrency ?? 1,
        enabled: values.get("enabled") === "on",
      };
      return schedule
        ? unwrap(
            api.PUT("/schedules/{schedule_id}", {
              params: { path: { schedule_id: schedule.id } },
              body,
            }),
          )
        : unwrap(
            api.POST("/projects/{project_id}/schedules", {
              params: { path: { project_id: projectId } },
              body,
            }),
          );
    },
    onSuccess: async () => {
      await client.invalidateQueries({
        queryKey: schedulesQuery(projectId).queryKey,
      });
      onClose();
    },
  });

  return (
    <Dialog
      open
      onOpenChange={onClose}
      title={schedule ? "Edit schedule" : "New schedule"}
      description="A run is skipped while the previous one is still going."
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field label="Name">
          {(control) => (
            <Input
              {...control}
              name="name"
              required
              maxLength={100}
              defaultValue={schedule?.name}
              placeholder="Nightly regression"
            />
          )}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="What to run">
            {(control) => (
              <Select
                {...control}
                value={kind}
                onChange={(event) =>
                  setKind(event.target.value as ScheduleInput["kind"])
                }
              >
                <option value="tests">Saved tests</option>
                <option value="pages">Page checks</option>
              </Select>
            )}
          </Field>
          {kind === "tests" && (
            <Field label="Suite">
              {(control) => (
                <Select
                  {...control}
                  key={suites?.length}
                  name="suite"
                  defaultValue={schedule?.suite_id ?? ""}
                >
                  <option value="">All approved tests</option>
                  {suites?.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="How often">
            {(control) => (
              <Select
                {...control}
                value={rhythm}
                onChange={(event) => setRhythm(event.target.value as Rhythm)}
              >
                <option value="daily">Every day</option>
                <option value="weekdays">Monday to Friday</option>
                <option value="weekly">Once a week</option>
                <option value="hours">Several times a day</option>
                <option value="custom">Cron expression</option>
              </Select>
            )}
          </Field>
          {rhythm === "custom" ? (
            <Field label="Cron" hint="Minute, hour, day, month, weekday.">
              {(control) => (
                <Input
                  {...control}
                  name="cron"
                  required
                  className="font-mono"
                  defaultValue={schedule?.cron ?? "0 6 * * *"}
                />
              )}
            </Field>
          ) : rhythm === "hours" ? (
            <Field label="Every">
              {(control) => (
                <Select {...control} name="hours" defaultValue={known.hours}>
                  {["1", "2", "3", "4", "6", "8", "12"].map((value) => (
                    <option key={value} value={value}>
                      {value} {value === "1" ? "hour" : "hours"}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          ) : (
            <Field label="At">
              {(control) => (
                <Input
                  {...control}
                  name="time"
                  type="time"
                  required
                  defaultValue={known.time}
                />
              )}
            </Field>
          )}
          {rhythm === "weekly" && (
            <Field label="Day">
              {(control) => (
                <Select {...control} name="day" defaultValue={known.day}>
                  {DAYS.map((name, index) => (
                    <option key={name} value={index}>
                      {name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
          <Field label="Time zone">
            {(control) => (
              <Select {...control} name="timezone" defaultValue={zone}>
                {[...new Set([zone, here, "UTC", ...zones])].map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        {kind === "tests" && (
          <>
            <Field label="Where">
              {(control) => (
                <Select
                  {...control}
                  value={environmentId}
                  onChange={(event) => setEnvironmentId(event.target.value)}
                >
                  <option value="">Project address</option>
                  {environments?.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            {environment?.allow_writes !== false && (
              <Choice
                kind="checkbox"
                name="writes"
                defaultChecked={schedule?.allow_writes}
                label="Let tests send made-up data"
                hint="Nobody is watching. Only allow this on a site where it is safe."
              />
            )}
          </>
        )}
        <Choice
          kind="checkbox"
          name="enabled"
          defaultChecked={schedule?.enabled ?? true}
          label="Switched on"
        />
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={save.isPending}>
            Save schedule
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
