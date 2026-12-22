import {
  Check,
  CircleDashed,
  CircleHelp,
  CircleSlash,
  Clock,
  Eye,
  type LucideIcon,
  Minus,
  Pause,
  TriangleAlert,
  X,
} from "lucide-react";
import { cn } from "~/shared/lib/cn";

export type Tone = "pass" | "fail" | "blocked" | "running" | "idle";

export const toneFill: Record<Tone, string> = {
  pass: "bg-pass",
  fail: "bg-fail",
  blocked: "bg-blocked",
  running: "bg-running",
  idle: "bg-idle",
};

type Look = { tone: Tone; label: string; icon: LucideIcon };

/** Every status the API can return, with one name, one color and one icon for the whole app. */
const LOOKS: Record<string, Look> = {
  // Runs
  queued: { tone: "idle", label: "Queued", icon: Clock },
  running: { tone: "running", label: "Running", icon: CircleDashed },
  pause_requested: { tone: "running", label: "Pausing", icon: Pause },
  paused: { tone: "blocked", label: "Paused", icon: Pause },
  cancel_requested: { tone: "running", label: "Stopping", icon: CircleSlash },
  cancelled: { tone: "idle", label: "Stopped", icon: CircleSlash },
  completed: { tone: "pass", label: "Completed", icon: Check },
  completed_read_only: { tone: "pass", label: "Completed", icon: Check },
  budget_exhausted: {
    tone: "blocked",
    label: "Stopped at its limit",
    icon: TriangleAlert,
  },
  flow_unfinished: {
    tone: "blocked",
    label: "Stopped at a flow",
    icon: TriangleAlert,
  },
  interrupted: { tone: "blocked", label: "Interrupted", icon: TriangleAlert },
  failed: { tone: "fail", label: "Failed", icon: X },
  tests_failed: { tone: "fail", label: "Tests failed", icon: X },
  // Tests
  passed: { tone: "pass", label: "Passed", icon: Check },
  inconclusive: { tone: "blocked", label: "Inconclusive", icon: CircleHelp },
  uncertain: { tone: "blocked", label: "Uncertain", icon: CircleHelp },
  blocked: { tone: "blocked", label: "Blocked", icon: Minus },
  stale: { tone: "idle", label: "Page changed", icon: CircleDashed },
  planned: { tone: "idle", label: "Planned", icon: Clock },
  seen: { tone: "running", label: "Seen", icon: Eye },
  observation: { tone: "blocked", label: "Observation", icon: Eye },
  // Workflows
  waiting: { tone: "idle", label: "Waiting", icon: Clock },
  completed_with_findings: {
    tone: "fail",
    label: "Completed with findings",
    icon: TriangleAlert,
  },
  partial: { tone: "blocked", label: "Partly tested", icon: CircleHelp },
  execution_error: {
    tone: "blocked",
    label: "Broke off",
    icon: TriangleAlert,
  },
  not_run: { tone: "idle", label: "Not run", icon: CircleDashed },
  // Findings
  verified: { tone: "fail", label: "Verified", icon: Check },
  intermittent: { tone: "blocked", label: "Intermittent", icon: TriangleAlert },
  unverified: { tone: "idle", label: "Not verified", icon: CircleHelp },
  needs_review: { tone: "blocked", label: "Needs review", icon: CircleHelp },
  suspected: { tone: "idle", label: "Suspected", icon: CircleHelp },
  not_reproduced: { tone: "idle", label: "Not seen again", icon: CircleDashed },
  reopened: { tone: "fail", label: "Came back", icon: TriangleAlert },
  resolved: { tone: "pass", label: "Resolved", icon: Check },
  false_positive: { tone: "idle", label: "Not a bug", icon: CircleSlash },
  ignored: { tone: "idle", label: "Ignored", icon: CircleSlash },
  // Saved tests
  skipped: { tone: "idle", label: "Skipped", icon: Minus },
  ready: { tone: "pass", label: "Approved", icon: Check },
  draft: { tone: "blocked", label: "Needs approval", icon: Clock },
  disabled: { tone: "idle", label: "Switched off", icon: CircleSlash },
  // Approvals
  proposed: { tone: "blocked", label: "Waiting for a decision", icon: Clock },
  approved: { tone: "running", label: "Approved", icon: Check },
  rejected: { tone: "idle", label: "Rejected", icon: X },
  executing: { tone: "running", label: "Creating issue", icon: CircleDashed },
  succeeded: { tone: "pass", label: "Issue created", icon: Check },
  expired: { tone: "idle", label: "Expired", icon: Clock },
};

export const statusLook = (status: string): Look =>
  LOOKS[status] ?? {
    tone: "idle",
    label: status.replaceAll("_", " "),
    icon: CircleHelp,
  };

export function StatusIcon({
  status,
  className,
}: {
  status: string;
  className?: string;
}) {
  const { tone, icon: Icon } = statusLook(status);
  return (
    <span
      aria-hidden
      className={cn(
        "inline-grid size-4 shrink-0 place-items-center rounded-sm text-white dark:text-black",
        toneFill[tone],
        className,
      )}
    >
      <Icon className="size-3" strokeWidth={3} />
    </span>
  );
}

export function Status({
  status,
  className,
}: {
  status: string;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap",
        className,
      )}
    >
      {status === "running" ? (
        <ActivityGlyph />
      ) : (
        <StatusIcon status={status} />
      )}
      {statusLook(status).label}
    </span>
  );
}

const DOTS = [0, 3, 1, 4, 2, 5, 3, 0, 4, 1, 5, 2];

/** Work in progress: a small field of dots. Decorative, so always put words next to it. */
export function ActivityGlyph({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cn("grid shrink-0 grid-cols-4 gap-[2px]", className)}
    >
      {DOTS.map((delay, index) => (
        <span
          // biome-ignore lint/suspicious/noArrayIndexKey: a fixed decorative grid
          key={index}
          className="size-[3px] animate-[glyph_1.2s_ease-in-out_infinite] rounded-[1px] bg-running"
          style={{ animationDelay: `${delay * 120}ms` }}
        />
      ))}
    </span>
  );
}

export type Segment = { tone: Tone; count: number; label: string };

/** Share of a whole by outcome. Text next to it must carry the same numbers. */
export function SegmentBar({
  segments,
  total,
  active = false,
  className,
}: {
  segments: Segment[];
  total: number;
  active?: boolean;
  className?: string;
}) {
  const shown = segments.filter((item) => item.count > 0);
  const summary = shown.map((item) => `${item.count} ${item.label}`).join(", ");
  return (
    <div
      role="img"
      aria-label={summary ? `${summary}, of ${total}` : `0 of ${total}`}
      className={cn(
        "flex h-1.5 gap-[2px] overflow-hidden rounded-full bg-tint",
        className,
      )}
    >
      {shown.map((item) => (
        <span
          key={item.label}
          className={cn(
            "h-full transition-[width] duration-500",
            toneFill[item.tone],
          )}
          style={{ width: `${(100 * item.count) / Math.max(total, 1)}%` }}
        />
      ))}
      {active && (
        <span className="relative h-full flex-1 overflow-hidden">
          <span className="absolute inset-y-0 w-2/5 animate-[sweep_1.8s_ease-in-out_infinite] rounded-full bg-running/45" />
        </span>
      )}
    </div>
  );
}

const SEVERITIES = [
  "informational",
  "low",
  "medium",
  "high",
  "critical",
] as const;
export type Severity = (typeof SEVERITIES)[number];
export const SEVERITY_ORDER = [...SEVERITIES].reverse();

/** Level as bars plus its name, so it never depends on color. */
export function SeverityMark({
  severity,
  className,
}: {
  severity: string;
  className?: string;
}) {
  const level = SEVERITIES.indexOf(severity as Severity);
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap",
        className,
      )}
    >
      <span aria-hidden className="flex items-end gap-[2px]">
        {[1, 2, 3, 4].map((step) => (
          <span
            key={step}
            className={cn(
              "w-[3px] rounded-[1px]",
              step > level
                ? "bg-line-strong"
                : level >= 3
                  ? "bg-fail"
                  : "bg-ink-2",
            )}
            style={{ height: 3 + step * 2 }}
          />
        ))}
      </span>
      <span className="capitalize">{severity}</span>
    </span>
  );
}
