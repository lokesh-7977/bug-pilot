import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { FileJson, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Field, Input, Textarea } from "~/shared/ui/field";
import {
  EmptyState,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
} from "~/shared/ui/layout";
import { Time } from "~/shared/ui/time";
import { toastError } from "~/shared/ui/toast";
import { type Contract, contractsQuery, refreshTests } from "./queries";

export function ContractsPanel({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const contracts = useQuery(contractsQuery(projectId));
  const [content, setContent] = useState("");
  const [name, setName] = useState("");
  const [removing, setRemoving] = useState<Contract | null>(null);
  const add = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/projects/{project_id}/contracts", {
          params: { path: { project_id: projectId } },
          body: { name: name.trim(), content },
        }),
      ),
    onSuccess: async () => {
      setContent("");
      setName("");
      await client.invalidateQueries({
        queryKey: contractsQuery(projectId).queryKey,
      });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/contracts/{contract_id}", {
          params: { path: { contract_id: id } },
        }),
      ),
    onSuccess: () => setRemoving(null),
    onError: toastError,
    onSettled: () =>
      client.invalidateQueries({
        queryKey: contractsQuery(projectId).queryKey,
      }),
  });

  const latest = new Map<string, number>();
  for (const item of contracts.data ?? [])
    latest.set(item.name, Math.max(latest.get(item.name) ?? 0, item.version));

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <Panel>
        <PanelHeader
          title="API specifications"
          description="BugPilot makes tests from them and checks that answers have the described shape."
        />
        {contracts.isPending ? (
          <Skeleton className="m-4 h-24" />
        ) : contracts.error ? (
          <Notice tone="error" className="m-4">
            {contracts.error.message}
          </Notice>
        ) : contracts.data.length === 0 ? (
          <EmptyState icon={FileJson} title="No specifications yet">
            Add the OpenAPI or Swagger file of your API.
          </EmptyState>
        ) : (
          <ul>
            {contracts.data.map((item) => (
              <ContractRow
                key={item.id}
                contract={item}
                newest={latest.get(item.name) === item.version}
                onRemove={() => setRemoving(item)}
              />
            ))}
          </ul>
        )}
      </Panel>
      <Panel>
        <PanelHeader title="Add a specification" />
        <form
          className="grid gap-4 p-4"
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <Field
            label="Name"
            hint="Use the same name again to add a new version and compare it."
          >
            {(control) => (
              <Input
                {...control}
                required
                maxLength={100}
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="Shop API"
              />
            )}
          </Field>
          <Field label="File" hint="OpenAPI 3 or Swagger 2, as JSON or YAML.">
            {(control) => (
              <Input
                {...control}
                type="file"
                accept=".json,.yaml,.yml"
                className="py-1.5"
                onChange={async (event) => {
                  const file = event.target.files?.[0];
                  if (!file) return;
                  setContent(await file.text());
                  setName(
                    (current) => current || file.name.split(".")[0] || "",
                  );
                }}
              />
            )}
          </Field>
          <Field label="Or paste it">
            {(control) => (
              <Textarea
                {...control}
                required
                spellCheck={false}
                className="max-h-72 min-h-32 font-mono text-sm"
                value={content}
                onChange={(event) => setContent(event.target.value)}
              />
            )}
          </Field>
          {add.error && <Notice tone="error">{add.error.message}</Notice>}
          <Button
            needs="write"
            type="submit"
            tone="solid"
            pending={add.isPending}
          >
            Add specification
          </Button>
        </form>
      </Panel>
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={() => setRemoving(null)}
        title={`Delete version ${removing?.version} of ${removing?.name}?`}
        description="Tests made from it stay."
        action="Delete version"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </div>
  );
}

function ContractRow({
  contract,
  newest,
  onRemove,
}: {
  contract: Contract;
  newest: boolean;
  onRemove: () => void;
}) {
  const client = useQueryClient();
  const make = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/contracts/{contract_id}/tests", {
          params: { path: { contract_id: contract.id } },
        }),
      ),
    onSuccess: () => refreshTests(client, contract.project_id),
    onError: toastError,
  });
  const breaking = contract.changes.filter(
    (item) => item.severity === "breaking",
  );
  const compatible = contract.changes.length - breaking.length;
  return (
    <li className="grid gap-3 border-t border-line px-4 py-3 first:border-t-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-medium">
            {contract.name}, version {contract.version}
          </h3>
          <p className="text-sm text-ink-3">
            {plural(contract.operations, "operation")}
            {contract.api_version && `, API ${contract.api_version}`}, added{" "}
            <Time value={contract.created_at} relative />
          </p>
        </div>
        <div className="flex gap-2">
          <Button
            needs="write"
            tone="ghost"
            size="icon"
            aria-label={`Delete version ${contract.version} of ${contract.name}`}
            onClick={onRemove}
          >
            <Trash2 aria-hidden />
          </Button>
          {newest && (
            <Button
              needs="write"
              pending={make.isPending}
              onClick={() => make.mutate()}
            >
              Make tests
            </Button>
          )}
        </div>
      </div>
      {make.data && (
        <Notice>
          {make.data.created} new, {make.data.updated} updated,{" "}
          {make.data.unchanged} unchanged.{" "}
          {make.data.need_approval > 0 &&
            `${plural(make.data.need_approval, "test")} need approval. `}
          <Link
            to="/projects/$projectId"
            params={{ projectId: contract.project_id }}
            search={{ tab: "tests" }}
            className="font-medium underline underline-offset-4"
          >
            Open tests
          </Link>
        </Notice>
      )}
      {contract.version > 1 && contract.changes.length > 0 && (
        <details>
          <summary className="cursor-pointer">
            {breaking.length > 0 ? (
              <strong className="font-medium text-fail-ink">
                {plural(breaking.length, "breaking change")}
              </strong>
            ) : (
              "No breaking changes"
            )}
            {compatible > 0 && `, ${compatible} compatible`}
          </summary>
          <ul className="mt-2 grid gap-1.5 text-sm">
            {contract.changes.map((item) => (
              <li key={`${item.where}${item.message}`}>
                <span
                  className={
                    item.severity === "breaking"
                      ? "font-medium text-fail-ink"
                      : "text-ink-3"
                  }
                >
                  {item.severity === "breaking" ? "Breaking" : "Compatible"}
                </span>{" "}
                <span className="font-mono">{item.where}</span>: {item.message}
              </li>
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}
