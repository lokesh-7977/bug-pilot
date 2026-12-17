import { useSuspenseQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { plural } from "~/shared/lib/format";
import { Code, Panel, PanelHeader } from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { capabilitiesQuery } from "./queries";
import { SystemStatusPanel } from "./system-status";

function Row({
  title,
  on,
  state,
  children,
}: {
  title: string;
  on: boolean;
  state: string;
  children: ReactNode;
}) {
  return (
    <div className="grid gap-x-6 gap-y-1 border-t border-line px-4 py-3.5 first:border-t-0 sm:grid-cols-[12rem_minmax(0,1fr)]">
      <dt className="grid content-start gap-0.5">
        <span className="font-medium">{title}</span>
        <span className="flex items-center gap-1.5 text-sm text-ink-2">
          <StatusIcon status={on ? "passed" : "not_run"} className="size-3.5" />
          {state}
        </span>
      </dt>
      <dd className="text-ink-2">{children}</dd>
    </div>
  );
}

/** Read only: these values live in the server's environment, never in the browser. */
export function SetupPanel() {
  const { data: setup } = useSuspenseQuery(capabilitiesQuery);
  return (
    <div className="grid max-w-3xl gap-6">
      <SystemStatusPanel />
      <Panel>
        <PanelHeader
          title="How it is set up"
          description="Set in the server's .env file. Restart the API and worker after a change. AI and GitHub are under Integrations."
        />
        <dl>
          <Row
            title="Saved logins"
            on={setup.saved_sessions}
            state={setup.saved_sessions ? "Ready" : "Turned off"}
          >
            {setup.saved_sessions ? (
              "Stored encrypted. Add them on a project's page."
            ) : (
              <>
                Needs <Code>SESSION_STATE_ENCRYPTION_KEY</Code>.
              </>
            )}
          </Row>
          <Row
            title="Sites it may open"
            on={setup.allowed_origins.length > 0}
            state={setup.allowed_origins.includes("*") ? "Any" : "Limited"}
          >
            {setup.allowed_origins.includes("*") ? (
              "Every address, except BugPilot's own database."
            ) : (
              <span className="font-mono text-sm">
                {setup.allowed_origins.join(", ") || "None"}
              </span>
            )}
          </Row>
          <Row title="Screenshots and files" on state="Stored">
            {setup.artifact_retention_days
              ? `Deleted ${plural(setup.artifact_retention_days, "day")} after a run ends.`
              : "Kept until their project is deleted."}
          </Row>
        </dl>
      </Panel>
    </div>
  );
}
