import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { FormEvent } from "react";
import { api, unwrap } from "~/shared/api/client";
import { formatPercent } from "~/shared/lib/format";
import { Allowed } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Choice, Field, Input, Select, Textarea } from "~/shared/ui/field";
import { Notice, Skeleton } from "~/shared/ui/layout";
import { Time } from "~/shared/ui/time";
import { toastError } from "~/shared/ui/toast";
import { FactSummary } from "./fact-summary";
import {
  type FactDetail,
  factQuery,
  KINDS,
  type NewKind,
  SOURCES,
  STATUSES,
} from "./queries";

const useSaved = (projectId: string, onClose: () => void) => {
  const client = useQueryClient();
  return async () => {
    await client.invalidateQueries({
      queryKey: ["projects", projectId, "product"],
    });
    onClose();
  };
};

type Props = { projectId: string; factId: string; onClose: () => void };

export function FactDialog({ projectId, factId, onClose }: Props) {
  const fact = useQuery(factQuery(projectId, factId));
  return (
    <Dialog open onOpenChange={onClose} title={fact.data?.name ?? "Details"}>
      {fact.error ? (
        <Notice tone="error">{fact.error.message}</Notice>
      ) : fact.data ? (
        <Details projectId={projectId} fact={fact.data} onClose={onClose} />
      ) : (
        <Skeleton className="h-60" />
      )}
    </Dialog>
  );
}

function Details({
  projectId,
  fact,
  onClose,
}: {
  projectId: string;
  fact: FactDetail;
  onClose: () => void;
}) {
  const onSuccess = useSaved(projectId, onClose);
  const path = { project_id: projectId, fact_id: fact.id };
  const save = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.PATCH("/projects/{project_id}/product/{fact_id}", {
          params: { path },
          body: {
            name: String(values.get("name")).trim(),
            status:
              (String(values.get("status")) as "approved" | "disputed") || null,
            note: String(values.get("note")).trim(),
            hidden: values.get("hidden") === "on",
            version: fact.version,
          },
        }),
      ),
    onSuccess,
  });
  const remove = useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/projects/{project_id}/product/{fact_id}", {
          params: { path },
        }),
      ),
    onSuccess,
    onError: toastError,
  });
  return (
    <div className="grid gap-5">
      {fact.outdated_correction && (
        <Notice tone="warning">
          Its sources changed after {fact.corrected_by} corrected it. Check
          whether the correction is still right.
        </Notice>
      )}
      <FactSummary fact={fact} />
      <section>
        <h3 className="mb-1 font-medium">Where this comes from</h3>
        {fact.sources.length === 0 ? (
          <p className="text-ink-2">
            From everything together: no source says it.
          </p>
        ) : (
          <ul className="grid gap-1">
            {fact.sources.map((item) => (
              <li
                key={`${item.type} ${item.ref}`}
                className="[overflow-wrap:anywhere]"
              >
                {SOURCES[item.type]} {item.ref}
                {item.version && `, version ${item.version}`}
                {item.run_id && (
                  <>
                    {", "}
                    <Link
                      to="/runs/$runId"
                      params={{ runId: item.run_id }}
                      className="underline underline-offset-4"
                    >
                      open the run
                    </Link>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-1 text-sm text-ink-3">
          {STATUSES[fact.status].label}, certainty{" "}
          {formatPercent(fact.confidence)}, version {fact.version}
        </p>
      </section>
      {fact.history.length > 0 && (
        <details>
          <summary className="cursor-pointer font-medium">
            Earlier versions
          </summary>
          <ol className="mt-2 grid gap-2">
            {fact.history.map((item) => (
              <li key={item.version} className="border-l-2 border-line pl-3">
                {item.version}. {item.name}
                <span className="block text-sm text-ink-3">
                  {STATUSES[item.status].label}, until{" "}
                  <Time value={item.until} />. {item.reason}, {item.actor}
                </span>
              </li>
            ))}
          </ol>
        </details>
      )}
      <Allowed needs="write">
        <form
          className="grid gap-4 border-t border-line pt-4"
          onSubmit={(event: FormEvent<HTMLFormElement>) => {
            event.preventDefault();
            save.mutate(new FormData(event.currentTarget));
          }}
        >
          <Field label="What is true">
            {(control) => (
              <Textarea
                {...control}
                name="name"
                required
                minLength={2}
                maxLength={1000}
                className="min-h-16"
                defaultValue={fact.name}
              />
            )}
          </Field>
          <Field label="Your judgement">
            {(control) => (
              <Select {...control} name="status" defaultValue="approved">
                <option value="approved">It is right</option>
                <option value="disputed">I doubt it</option>
                <option value="stale">It is not true any more</option>
                <option value="">No judgement, only a note</option>
              </Select>
            )}
          </Field>
          <Field label="Note (optional)">
            {(control) => (
              <Input
                {...control}
                name="note"
                maxLength={2000}
                defaultValue={fact.note}
              />
            )}
          </Field>
          <Choice
            kind="checkbox"
            name="hidden"
            defaultChecked={fact.hidden}
            label="Hide it"
            hint="For what does not matter. It can be shown again."
          />
          {save.error && <Notice tone="error">{save.error.message}</Notice>}
          <DialogActions>
            {fact.origin === "person" && (
              <Button
                tone="ghost"
                className="mr-auto"
                pending={remove.isPending}
                onClick={() => remove.mutate()}
              >
                Delete
              </Button>
            )}
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" tone="solid" pending={save.isPending}>
              Save
            </Button>
          </DialogActions>
        </form>
      </Allowed>
    </div>
  );
}

const ADDABLE: Record<NewKind, string> = {
  purpose: "What the product is for",
  feature: KINDS.feature.label,
  role: KINDS.role.label,
  persona: KINDS.persona.label,
  entity: KINDS.entity.label,
  rule: KINDS.rule.label,
};

export function AddFactDialog({
  projectId,
  onClose,
}: {
  projectId: string;
  onClose: () => void;
}) {
  const onSuccess = useSaved(projectId, onClose);
  const save = useMutation({
    mutationFn: (values: FormData) =>
      unwrap(
        api.POST("/projects/{project_id}/product", {
          params: { path: { project_id: projectId } },
          body: {
            kind: String(values.get("kind")) as NewKind,
            name: String(values.get("name")).trim(),
            note: String(values.get("note")).trim(),
          },
        }),
      ),
    onSuccess,
  });
  return (
    <Dialog
      open
      onOpenChange={onClose}
      title="Add knowledge"
      description="What you type counts as confirmed, with you as its source. A rule that tests should check belongs under Requirements."
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field label="Kind">
          {(control) => (
            <Select {...control} name="kind" defaultValue="purpose">
              {Object.entries(ADDABLE).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="What is true">
          {(control) => (
            <Textarea
              {...control}
              name="name"
              required
              minLength={2}
              maxLength={1000}
              placeholder="Dealers order solar panels and follow their deliveries."
            />
          )}
        </Field>
        <Field label="Note (optional)">
          {(control) => <Input {...control} name="note" maxLength={2000} />}
        </Field>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={save.isPending}>
            Add
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
