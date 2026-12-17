import type { ReactNode } from "react";
import { SegmentBar } from "~/shared/ui/status";
import type { ApplicationMap, Share } from "./queries";

const ROWS = [
  { key: "pages", label: "Pages", unknown: "Run a page check to find them" },
  { key: "forms", label: "Forms", unknown: "None seen yet" },
  {
    key: "endpoints",
    label: "API endpoints",
    unknown: "Add a specification or source code",
  },
  {
    key: "requirements",
    label: "Requirements",
    unknown: "Add a document or write one",
  },
] as const;

function ShareRow({
  label,
  share,
  unknown,
}: {
  label: string;
  share: Share;
  unknown: ReactNode;
}) {
  const other = share.tested - share.passing - share.failing;
  return (
    <div className="grid content-start gap-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <dt>{label}</dt>
        <dd
          className={
            share.total ? "tabular-nums" : "text-right text-sm text-ink-3"
          }
        >
          {share.total ? `${share.tested} of ${share.total} tested` : unknown}
        </dd>
      </div>
      {share.total > 0 && (
        <SegmentBar
          total={share.total}
          segments={[
            { tone: "pass", count: share.passing, label: "passing" },
            { tone: "fail", count: share.failing, label: "failing" },
            { tone: "blocked", count: other, label: "without a clear result" },
          ]}
        />
      )}
    </div>
  );
}

/** Real counts only. What BugPilot has not seen is shown as unknown, never as covered. */
export const CoverageRows = ({ map }: { map: ApplicationMap }) => (
  <dl className="grid gap-x-10 gap-y-5 p-4 sm:grid-cols-2">
    {ROWS.map((row) => (
      <ShareRow
        key={row.key}
        label={row.label}
        share={map[row.key]}
        unknown={row.unknown}
      />
    ))}
  </dl>
);
