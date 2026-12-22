import { useQuery } from "@tanstack/react-query";
import { Download, Sparkles } from "lucide-react";
import { useState } from "react";
import { toMarkdown } from "~/features/findings/fix-prompt";
import { api, unwrap } from "~/shared/api/client";
import { downloadText } from "~/shared/lib/download";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { CopyButton } from "~/shared/ui/copy-button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";
import { Notice, Skeleton } from "~/shared/ui/layout";

/** Tests with these results have a prompt. The others need nothing. */
export const NEEDS_WORK = ["failed", "observation", "inconclusive", "blocked"];

type About = { runId: string; testId?: string; workflow?: string };

/** For a coding agent or a developer: about one test, or about every failing one. */
export function TestPromptButton(about: About) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)}>
        <Sparkles aria-hidden />
        {titleOf(about)}
      </Button>
      {open && <TestPromptDialog {...about} onClose={() => setOpen(false)} />}
    </>
  );
}

const titleOf = ({ testId }: About) =>
  testId ? "Prompt for this test" : "Prompt for failing tests";

function TestPromptDialog({
  runId,
  testId,
  workflow,
  onClose,
}: About & { onClose: () => void }) {
  const { data, error } = useQuery({
    queryKey: ["runs", runId, "test-prompt", testId ?? "", workflow ?? ""],
    queryFn: () =>
      unwrap(
        api.GET("/runs/{run_id}/test-prompt", {
          params: {
            path: { run_id: runId },
            query: { test_id: testId ? [testId] : undefined, workflow },
          },
        }),
      ),
  });
  return (
    <Dialog
      open
      onOpenChange={onClose}
      title={titleOf({ runId, testId })}
      description="Give this to a coding agent or a developer. BugPilot does not change your code."
    >
      <div className="grid gap-4">
        {error ? (
          <Notice tone="error">{error.message}</Notice>
        ) : !data ? (
          <Skeleton className="h-72" />
        ) : (
          <>
            {!testId && (
              <p className="text-ink-2">
                {`About ${plural(data.tests, "test")}.`}
                {data.left_out > 0 &&
                  ` ${plural(data.left_out, "more test")} did not fit. Open a test to get its own prompt.`}
              </p>
            )}
            <pre className="max-h-[50dvh] overflow-auto whitespace-pre-wrap rounded-md border border-line bg-tint p-3 font-mono text-sm [overflow-wrap:anywhere]">
              {data.text}
            </pre>
          </>
        )}
        <DialogActions>
          {data && (
            <>
              <Button
                size="sm"
                onClick={() =>
                  downloadText(
                    `test-prompt-${runId.slice(0, 8)}.md`,
                    "text/markdown",
                    toMarkdown(data.text),
                  )
                }
              >
                <Download aria-hidden />
                Markdown
              </Button>
              <CopyButton value={data.text} label="Copy prompt" />
            </>
          )}
        </DialogActions>
      </div>
    </Dialog>
  );
}
