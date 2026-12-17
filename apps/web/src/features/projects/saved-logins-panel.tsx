import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Trash2, Upload } from "lucide-react";
import { useRef } from "react";
import { capabilitiesQuery } from "~/features/settings/queries";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import {
  Code,
  EmptyState,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
} from "~/shared/ui/layout";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";
import { type Project, savedLoginsQuery } from "./queries";

/** References are random; their first characters are enough to tell them apart. */
export const loginName = (reference: string) =>
  `Login ${reference.slice(0, 8)}`;

async function readState(file: File) {
  try {
    return JSON.parse(await file.text()) as Record<string, unknown>;
  } catch {
    throw new Error("That file is not a saved browser session (JSON).");
  }
}

export function SavedLoginsPanel({ project }: { project: Project }) {
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const { data: setup } = useQuery(capabilitiesQuery);
  const logins = useQuery(savedLoginsQuery(project.id));
  const refresh = () =>
    client.invalidateQueries({
      queryKey: savedLoginsQuery(project.id).queryKey,
    });

  const save = useMutation({
    mutationFn: async (file: File) =>
      unwrap(
        api.POST("/projects/{project_id}/sessions", {
          params: { path: { project_id: project.id } },
          body: { storage_state: await readState(file) },
        }),
      ),
    onSuccess: async () => {
      toast("Login saved");
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (reference: string) =>
      unwrap(
        api.DELETE("/projects/{project_id}/sessions/{reference}", {
          params: { path: { project_id: project.id, reference } },
        }),
      ),
    onSuccess: async () => {
      toast("Login removed");
      await refresh();
    },
    onError: toastError,
  });

  if (setup && !setup.saved_sessions) {
    return (
      <Panel>
        <EmptyState icon={KeyRound} title="Saved logins are turned off">
          Set <Code>SESSION_STATE_ENCRYPTION_KEY</Code> on the server so logins
          can be stored encrypted.
        </EmptyState>
      </Panel>
    );
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <Panel>
        <PanelHeader
          title="Saved logins"
          description="Let a run start signed in. Stored encrypted, and never shown again."
        >
          <input
            ref={input}
            type="file"
            accept="application/json,.json"
            className="hidden"
            aria-label="Saved browser session file"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) save.mutate(file);
            }}
          />
          <Button
            needs="configure"
            pending={save.isPending}
            onClick={() => input.current?.click()}
          >
            {!save.isPending && <Upload aria-hidden />}
            Upload a login
          </Button>
        </PanelHeader>
        {save.error && (
          <Notice tone="error" className="m-4">
            {save.error.message}
          </Notice>
        )}
        {logins.isPending ? (
          <Skeleton className="m-4 h-20" />
        ) : logins.error ? (
          <Notice tone="error" className="m-4">
            {logins.error.message}
          </Notice>
        ) : logins.data.length === 0 ? (
          <EmptyState icon={KeyRound} title="No saved logins">
            Only needed when the pages you want to test are behind a sign-in.
          </EmptyState>
        ) : (
          <ul>
            {logins.data.map((item) => (
              <li
                key={item.credential_reference}
                className="flex items-center justify-between gap-4 border-t border-line px-4 py-2.5 first:border-t-0"
              >
                <span>
                  <span className="block font-medium">
                    {loginName(item.credential_reference)}
                  </span>
                  <span className="text-sm text-ink-3">
                    Saved <Time value={item.created_at} />
                  </span>
                </span>
                <Button
                  needs="configure"
                  tone="ghost"
                  size="icon"
                  aria-label={`Remove ${loginName(item.credential_reference)}`}
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(item.credential_reference)}
                >
                  <Trash2 aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel className="grid gap-3 p-4">
        <h2 className="font-medium">How to make the file</h2>
        <p className="text-ink-2">
          Run this, sign in with a test account in the window that opens, then
          close the window.
        </p>
        <pre className="whitespace-pre-wrap rounded-md bg-tint p-3 font-mono text-sm [overflow-wrap:anywhere]">
          npx playwright codegen{"\n"} --save-storage=login.json{"\n"}{" "}
          {project.url}
        </pre>
        <p className="text-ink-2">
          The file gives access to that account. Use a test account, and delete
          the file after you upload it.
        </p>
      </Panel>
    </div>
  );
}
