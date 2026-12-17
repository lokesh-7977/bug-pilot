import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileCode } from "lucide-react";
import type { FormEvent } from "react";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Field, Input } from "~/shared/ui/field";
import {
  Code,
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
import { toastError } from "~/shared/ui/toast";
import { asForm, refreshProject, sourceQuery } from "./queries";

export function SourcePanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const source = useQuery(sourceQuery(projectId));
  const onSettled = () => refreshProject(client, projectId);
  const params = { path: { project_id: projectId } };
  const upload = useMutation({
    mutationFn: (file: File) =>
      unwrap(
        api.POST("/projects/{project_id}/source", {
          params,
          ...asForm({ file }),
        }),
      ),
    onSettled,
  });
  const github = useMutation({
    mutationFn: (body: { repository: string; ref: string }) =>
      unwrap(
        api.POST("/projects/{project_id}/source/github", { params, body }),
      ),
    onSettled,
  });
  const remove = useMutation({
    mutationFn: () =>
      unwrap(api.DELETE("/projects/{project_id}/source", { params })),
    onError: toastError,
    onSettled,
  });

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <Panel>
        <PanelHeader
          title="Source code"
          description="BugPilot looks for pages and API endpoints in it. The code itself is not stored."
        >
          {source.data && (
            <Button
              needs="write"
              tone="ghost"
              pending={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Remove
            </Button>
          )}
        </PanelHeader>
        {source.isPending ? (
          <Skeleton className="m-4 h-24" />
        ) : source.error ? (
          <Notice tone="error" className="m-4">
            {source.error.message}
          </Notice>
        ) : source.data ? (
          <Analysis snapshot={source.data} />
        ) : (
          <EmptyState icon={FileCode} title="No source code yet">
            With it, the app map also shows what a visitor cannot reach.
          </EmptyState>
        )}
      </Panel>
      <div className="grid gap-6">
        <Panel>
          <PanelHeader title="From GitHub" />
          <form
            className="grid gap-4 p-4"
            onSubmit={(event: FormEvent<HTMLFormElement>) => {
              event.preventDefault();
              const values = new FormData(event.currentTarget);
              github.mutate({
                repository: String(values.get("repository")).trim(),
                ref: String(values.get("ref")).trim(),
              });
            }}
          >
            <Field label="Repository">
              {(control) => (
                <Input
                  {...control}
                  name="repository"
                  required
                  placeholder="owner/name"
                />
              )}
            </Field>
            <Field label="Branch (optional)">
              {(control) => <Input {...control} name="ref" />}
            </Field>
            {github.error && (
              <Notice tone="error">{github.error.message}</Notice>
            )}
            <Button
              needs="write"
              type="submit"
              tone="solid"
              pending={github.isPending}
            >
              Read repository
            </Button>
          </form>
        </Panel>
        <Panel>
          <PanelHeader title="From a file" />
          <form
            className="grid gap-4 p-4"
            onSubmit={(event: FormEvent<HTMLFormElement>) => {
              event.preventDefault();
              const form = event.currentTarget;
              upload.mutate(new FormData(form).get("file") as File, {
                onSuccess: () => form.reset(),
              });
            }}
          >
            <Field
              label="Zip file"
              hint="Up to 50 MB. Leave out node_modules and other dependencies."
            >
              {(control) => (
                <Input
                  {...control}
                  name="file"
                  type="file"
                  required
                  accept=".zip"
                  className="py-1.5"
                />
              )}
            </Field>
            {upload.error && (
              <Notice tone="error">{upload.error.message}</Notice>
            )}
            <Button needs="write" type="submit" pending={upload.isPending}>
              Read file
            </Button>
          </form>
        </Panel>
      </div>
    </div>
  );
}

function Analysis({ snapshot }: { snapshot: Schemas["SnapshotView"] }) {
  const { files, frameworks, routes, unreadable_files } = snapshot.analysis;
  return (
    <>
      <p className="px-4 py-3 text-ink-2">
        {snapshot.name}
        {snapshot.revision && (
          <>
            {" at "}
            <Code>{snapshot.revision.slice(0, 12)}</Code>
          </>
        )}
        , read <Time value={snapshot.created_at} />. {plural(files, "file")}
        {frameworks.length > 0 && `, ${frameworks.join(", ")}`}.
        {unreadable_files > 0 &&
          ` ${plural(unreadable_files, "file")} could not be read.`}
      </p>
      {routes.length === 0 ? (
        <Notice className="mx-4 mb-4">
          No pages or endpoints were recognised. BugPilot knows the common
          patterns of FastAPI, Flask, Django, Express, NestJS, Next.js,
          SvelteKit, TanStack, React Router and Vue Router.
        </Notice>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Address</Th>
              <Th>Found in</Th>
            </tr>
          </thead>
          <tbody>
            {routes.map((route) => (
              <tr key={`${route.kind} ${route.method} ${route.path}`}>
                <Td className="break-all font-mono text-sm">
                  {route.kind === "page" ? "Page" : route.method} {route.path}
                </Td>
                <Td className="break-all font-mono text-sm text-ink-3">
                  {route.file}:{route.line}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </>
  );
}
