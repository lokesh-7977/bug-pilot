import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";
import { meQuery } from "~/features/auth/queries";
import { projectsQuery } from "~/features/projects/queries";
import { AiCheck } from "~/features/settings/ai-check";
import { capabilitiesQuery } from "~/features/settings/queries";
import { formatUsd } from "~/shared/lib/format";
import { buttonStyle } from "~/shared/ui/button";
import { CopyButton } from "~/shared/ui/copy-button";
import { Select } from "~/shared/ui/field";
import { Code, Panel } from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";

const PROVIDERS = {
  anthropic: {
    name: "Anthropic",
    lines: [
      "AI_PROVIDER=anthropic",
      "AI_MODEL=claude-opus-5-5",
      "AI_API_KEY=your key",
      "AI_MAX_TOKEN_RATE=20",
    ],
  },
  gemini: {
    name: "Gemini",
    lines: [
      "AI_PROVIDER=gemini",
      "AI_MODEL=gemini-3.5-flash-lite",
      "AI_API_KEY=your key",
      "AI_MAX_TOKEN_RATE=price of 1 million output tokens in USD",
    ],
  },
  openai: {
    name: "OpenAI",
    lines: [
      "AI_PROVIDER=openai",
      "AI_MODEL=name of the model",
      "AI_API_KEY=your key",
      "AI_MAX_TOKEN_RATE=price of 1 million output tokens in USD",
    ],
  },
  ollama: {
    name: "Ollama, on this computer",
    lines: ["AI_PROVIDER=ollama", "AI_MODEL=name of the model"],
  },
} as const;

const CLI = "uvx --from ./apps/cli bugpilot";
const MCP = `claude mcp add bugpilot \\
  --env BUGPILOT_URL=http://localhost:8000 \\
  --env BUGPILOT_TOKEN=your-access-token \\
  -- ${CLI} mcp`;
const GATE = `export BUGPILOT_URL=http://localhost:8000
export BUGPILOT_TOKEN=your-access-token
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

/** Keys stay in the server's .env file, so nothing on this page can read or leak them. */
export function Integrations() {
  const { data: setup } = useSuspenseQuery(capabilitiesQuery);
  const { data: me } = useQuery(meQuery);
  const { data: projects = [] } = useQuery(projectsQuery);
  const [provider, setProvider] = useState<keyof typeof PROVIDERS>(
    setup.provider,
  );
  const [projectId, setProjectId] = useState("");
  const project = projectId || projects[0]?.id;
  const github = setup.github_repositories;

  return (
    <div className="grid max-w-4xl gap-4">
      <Section
        title="AI model"
        status={setup.form_testing ? "Settings filled in" : "Not set up"}
      >
        <p>
          {setup.form_testing
            ? `Uses ${setup.model}, at most ${formatUsd(setup.max_run_cost_usd)} for each run. Check the connection once after every change.`
            : `Form tests, user journeys and test drafts need one. Scans, saved tests and schedules do not. Missing: ${setup.form_testing_reason}.`}
        </p>
        {setup.form_testing && me?.operator && <AiCheck />}
        <details className="w-full" open={!setup.form_testing}>
          <summary className="cursor-pointer">
            {setup.form_testing ? "Use another model" : "How to set it up"}
          </summary>
          <div className="mt-3 grid gap-3">
            <p>
              Put these lines in the server's <Code>.env</Code> file, then run{" "}
              <Code>docker compose up -d</Code>. The rate keeps the spending
              limit: use the higher of the input and output price.
            </p>
            <Select
              aria-label="Provider"
              className="max-w-64"
              value={provider}
              onChange={(event) =>
                setProvider(event.target.value as typeof provider)
              }
            >
              {Object.entries(PROVIDERS).map(([key, item]) => (
                <option key={key} value={key}>
                  {item.name}
                </option>
              ))}
            </Select>
            <Snippet
              label="Copy lines"
              text={[
                ...PROVIDERS[provider].lines,
                "ALLOW_MODEL_CALLS=true",
              ].join("\n")}
            />
          </div>
        </details>
      </Section>

      <Section
        title="GitHub"
        status={github.length ? "Set up" : "Not set up"}
        ok={github.length > 0}
      >
        <p>
          {github.length
            ? `Makes issues from findings in ${github.join(", ")}. A person approves each issue first.`
            : "Make issues from findings, and read source code from a private repository."}
        </p>
        {github.length ? (
          <Link to="/approvals" className={buttonStyle({ size: "sm" })}>
            Open approvals
          </Link>
        ) : (
          <Snippet
            label="Copy lines"
            text={"GITHUB_TOKEN=your token\nGITHUB_REPOSITORIES=owner/name"}
          />
        )}
      </Section>

      <Section title="Coding agents (MCP)">
        <p>
          Lets Claude Code, Cursor and other agents read findings, fix them and
          check the fix. The agent can do what your access token allows, and no
          more. Run this in the BugPilot folder:
        </p>
        <Snippet label="Copy command" text={MCP} />
      </Section>

      <Section title="Command line and CI">
        <p>
          Ends with an error when tests fail, so it can stop a release. Ready
          files for GitHub Actions and GitLab are in <Code>docs/examples</Code>.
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
