import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";
import { meQuery } from "~/features/auth/queries";
import { projectsQuery } from "~/features/projects/queries";
import {
  capabilitiesQuery,
  connectionsQuery,
} from "~/features/settings/queries";
import { formatUsd } from "~/shared/lib/format";
import { buttonStyle } from "~/shared/ui/button";
import { CopyButton } from "~/shared/ui/copy-button";
import { Select } from "~/shared/ui/field";
import { Code, Notice, Panel } from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { AiForm, GitHubForm, QdrantForm } from "./connection-form";

const CLI = "uvx --from ./apps/cli bugpilot";
const MCP = `claude mcp add bugpilot \\
  --env BUGPILOT_URL=http://localhost:8000 \\
  --env BUGPILOT_TOKEN=your-token \\
  -- ${CLI} mcp`;
const GATE = `export BUGPILOT_URL=http://localhost:8000
export BUGPILOT_TOKEN=your-token
${CLI} test "My project" --suite "Smoke test" --junit results.xml`;

function Section({
  title,
  status,
  ok,
  children,
}: {
  title: string;
  status?: string;
  ok?: boolean;
  children: ReactNode;
}) {
  return (
    <Panel className="grid gap-x-8 gap-y-3 p-5 md:grid-cols-[13rem_minmax(0,1fr)]">
      <div className="grid content-start gap-1">
        <h2 className="text-base font-medium">{title}</h2>
        {status && (
          <p className="flex items-center gap-1.5 text-sm text-ink-2">
            <StatusIcon
              status={ok ? "passed" : "not_run"}
              className="size-3.5"
            />
            {status}
          </p>
        )}
      </div>
      <div className="grid min-w-0 justify-items-start gap-3 text-ink-2">
        {children}
      </div>
    </Panel>
  );
}

const TokenLink = ({ children }: { children: ReactNode }) => (
  <Link
    to="/settings"
    search={{ tab: "account" }}
    className="underline underline-offset-4"
  >
    {children}
  </Link>
);

function Snippet({ text, label }: { text: string; label: string }) {
  return (
    <div className="grid w-full gap-2">
      <pre className="overflow-x-auto rounded-sm bg-tint p-3 font-mono text-sm text-ink">
        {text}
      </pre>
      <span className="justify-self-start">
        <CopyButton value={text} label={label} />
      </span>
    </div>
  );
}

/** People who are not the operator see what is connected, but not the forms. */
export function Integrations() {
  const { data: setup } = useSuspenseQuery(capabilitiesQuery);
  const { data: me } = useSuspenseQuery(meQuery);
  const { data: projects = [] } = useQuery(projectsQuery);
  const connections = useQuery({
    ...connectionsQuery,
    enabled: me.operator,
  });
  const [projectId, setProjectId] = useState("");
  const project = projectId || projects[0]?.id;
  const github = setup.github_repositories;
  const saved = connections.data;

  return (
    <div className="grid max-w-4xl gap-4">
      {connections.error && (
        <Notice tone="error">{connections.error.message}</Notice>
      )}
      {saved && !saved.can_save && (
        <Notice tone="warning">
          Keys cannot be saved yet, because the server has no{" "}
          <Code>SESSION_STATE_ENCRYPTION_KEY</Code> to encrypt them with.
        </Notice>
      )}
      <Section
        title="AI model"
        status={setup.form_testing ? "Ready" : "Not ready"}
        ok={setup.form_testing}
      >
        <p>
          {setup.form_testing
            ? `Uses ${setup.model}, at most ${formatUsd(setup.max_run_cost_usd)} for each run.`
            : `User journeys and test drafts need one. Website tests, saved tests and schedules do not. ${setup.form_testing_reason?.replace("under Integrations", "below")}.`}
        </p>
        {saved && <AiForm saved={saved.ai} />}
      </Section>

      <Section
        title="GitHub"
        status={github.length ? "Ready" : "Not set up"}
        ok={github.length > 0}
      >
        <p>
          {github.length
            ? `Makes issues from findings in ${github.join(", ")}. A person approves each issue first.`
            : "Makes issues from findings, and reads source code from a private repository."}
        </p>
        {github.length > 0 && (
          <Link to="/approvals" className={buttonStyle({ size: "sm" })}>
            Open approvals
          </Link>
        )}
        {saved && <GitHubForm saved={saved.github} />}
      </Section>

      <Section title="Coding agents (MCP)">
        <p>
          Lets Claude Code, Cursor and other agents read findings, fix them and
          check the fix. An agent cannot type a password, so{" "}
          <TokenLink>make a token for it</TokenLink>. It can do what you can do
          with projects, and cannot change accounts or keys. Run this in the
          BugPilot folder:
        </p>
        <Snippet label="Copy command" text={MCP} />
      </Section>

      <Section title="Command line and CI">
        <p>
          Ends with an error when tests fail, so it can stop a release. Ready
          files for GitHub Actions and GitLab are in <Code>docs/examples</Code>.
          It needs <TokenLink>a token</TokenLink> too.
        </p>
        <Snippet label="Copy commands" text={GATE} />
      </Section>

      <Section title="Slack and webhooks">
        <p>
          Get a message when a run ends. Each project has its own list. A
          webhook can also reach email and other services.
        </p>
        {project ? (
          <div className="flex flex-wrap gap-2">
            <Select
              aria-label="Project"
              className="w-56"
              value={project}
              onChange={(event) => setProjectId(event.target.value)}
            >
              {projects.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
            <Link
              to="/projects/$projectId"
              params={{ projectId: project }}
              search={{ tab: "notifications" }}
              className={buttonStyle()}
            >
              Open its notifications
            </Link>
          </div>
        ) : (
          <p>Add a project first.</p>
        )}
      </Section>

      {saved && (
        <Section title="Document search">
          <p>
            The Qdrant that comes with BugPilot needs no key. Enter one only
            when you use Qdrant Cloud.
          </p>
          <details className="w-full" open={Boolean(saved.qdrant)}>
            <summary className="cursor-pointer">Qdrant key</summary>
            <div className="mt-3">
              <QdrantForm saved={saved.qdrant} />
            </div>
          </details>
        </Section>
      )}

      <Section title="One-time codes">
        <p>
          Tests can read codes and links from a Mailpit test mailbox, work out
          the codes of an authenticator app, or ask a person during the run. Set
          the mailbox in an environment of the project. Text messages cannot be
          read automatically: a person types those codes.
        </p>
      </Section>
    </div>
  );
}
