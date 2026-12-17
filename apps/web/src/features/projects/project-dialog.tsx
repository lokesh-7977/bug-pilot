import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { capabilitiesQuery } from "~/features/settings/queries";
import { workspacesQuery } from "~/features/workspaces/queries";
import { useTargets } from "~/features/workspaces/share-panel";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Field, Input, Select } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { type Project, projectsQuery } from "./queries";

const Form = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Give the project a name")
    .max(100, "Use at most 100 characters"),
  url: z
    .url({
      protocol: /^https?$/,
      error: "Enter a full address, such as https://example.com",
    })
    .max(2048),
  workspace_id: z.string(),
});

export function ProjectDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (project: Project) => void;
}) {
  const client = useQueryClient();
  const { data: setup } = useQuery(capabilitiesQuery);
  const targets = useTargets();
  const anySite = !setup || setup.allowed_origins.includes("*");
  const { register, handleSubmit, reset, formState } = useForm({
    resolver: zodResolver(Form),
    defaultValues: { name: "", url: "", workspace_id: "" },
  });
  const create = useMutation({
    mutationFn: (body: z.infer<typeof Form>) =>
      unwrap(
        api.POST("/projects", {
          body: { ...body, workspace_id: body.workspace_id || null },
        }),
      ),
    onSuccess: async (project) => {
      await Promise.all([
        client.invalidateQueries({ queryKey: projectsQuery.queryKey }),
        client.invalidateQueries({ queryKey: workspacesQuery.queryKey }),
      ]);
      reset();
      onOpenChange(false);
      onCreated(project);
    },
  });

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Add a project"
      description="A project is one web app that BugPilot opens and tests."
    >
      <form
        className="grid gap-4"
        noValidate
        onSubmit={handleSubmit((values) => create.mutate(values))}
      >
        <Field label="Name" error={formState.errors.name?.message}>
          {(control) => (
            <Input
              {...control}
              {...register("name")}
              placeholder="Storefront"
            />
          )}
        </Field>
        <Field
          label="Address"
          error={formState.errors.url?.message}
          hint={
            anySite
              ? "Any site you own or have permission to test, including apps running on this computer."
              : `Allowed on this installation: ${setup.allowed_origins.join(", ")}`
          }
        >
          {(control) => (
            <Input
              {...control}
              {...register("url")}
              type="url"
              inputMode="url"
              placeholder={
                anySite ? "https://example.com" : setup.allowed_origins[0]
              }
            />
          )}
        </Field>
        {targets.length > 0 && (
          <Field label="Who can open it">
            {(control) => (
              <Select {...control} {...register("workspace_id")}>
                <option value="">Only me</option>
                {targets.map((item) => (
                  <option key={item.id} value={item.id}>
                    Everyone in {item.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
        {create.error && <Notice tone="error">{create.error.message}</Notice>}
        <DialogActions>
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" tone="solid" pending={create.isPending}>
            Add project
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
