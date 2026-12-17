import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Field, Input, Select, Textarea } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { toastError } from "~/shared/ui/toast";
import { type Requirement, refreshProject } from "./queries";

export const REVIEW: Record<Requirement["status"], string> = {
  proposed: "To review",
  accepted: "Accepted",
  rejected: "Rejected",
  outdated: "No longer in its document",
};

export function RequirementDialog({
  projectId,
  requirement,
  onClose,
}: {
  projectId: string;
  /** Left out for a new one. */
  requirement?: Requirement;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const onSuccess = async () => {
    await refreshProject(client, projectId);
    onClose();
  };
  const save = useMutation({
    mutationFn: (values: FormData) => {
      const text = String(values.get("text")).trim();
      const feature = String(values.get("feature")).trim();
      if (!requirement)
        return unwrap(
          api.POST("/projects/{project_id}/requirements", {
            params: { path: { project_id: projectId } },
            body: { text, feature },
          }),
        );
      const status = String(values.get("status")) as Requirement["status"];
      return unwrap(
        api.PATCH("/requirements/{requirement_id}", {
          params: { path: { requirement_id: requirement.id } },
          // An outdated one stays outdated until a person decides otherwise.
          body: {
            text,
            feature,
            status: status === "outdated" ? null : status,
          },
        }),
      );
    },
    onSuccess,
  });
  const remove = useMutation({
    mutationFn: (requirement_id: string) =>
      unwrap(
        api.DELETE("/requirements/{requirement_id}", {
          params: { path: { requirement_id } },
        }),
      ),
    onSuccess,
    onError: toastError,
  });
  const choices = Object.entries(REVIEW).filter(
    ([key]) => key !== "outdated" || requirement?.status === "outdated",
  );

  return (
    <Dialog
      open
      onOpenChange={onClose}
      title={requirement ? `Edit ${requirement.key}` : "Write a requirement"}
    >
      <form
        className="grid gap-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field
          label="Requirement"
          hint="One rule that is either kept or broken."
        >
          {(control) => (
            <Textarea
              {...control}
              name="text"
              required
              minLength={3}
              maxLength={4000}
              defaultValue={requirement?.text}
              placeholder="A coupon can only be applied once per order."
            />
          )}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Feature (optional)">
            {(control) => (
              <Input
                {...control}
                name="feature"
                maxLength={120}
                defaultValue={requirement?.feature}
                placeholder="Cart"
              />
            )}
          </Field>
          {requirement && (
            <Field label="Status">
              {(control) => (
                <Select
                  {...control}
                  name="status"
                  defaultValue={requirement.status}
                >
                  {choices.map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
        </div>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <DialogActions>
          {requirement && (
            <Button
              tone="ghost"
              className="mr-auto"
              pending={remove.isPending}
              onClick={() => remove.mutate(requirement.id)}
            >
              Delete
            </Button>
          )}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" tone="solid" pending={save.isPending}>
            Save requirement
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
