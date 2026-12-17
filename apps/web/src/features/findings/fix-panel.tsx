import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RotateCcw, Sparkles } from "lucide-react";
import { useState } from "react";
import { downloadText } from "~/shared/lib/download";
import { can, useRole } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
import { CopyButton } from "~/shared/ui/copy-button";
import { Choice, Field, Select, Textarea } from "~/shared/ui/field";
import { Notice, Panel, PanelHeader, Skeleton } from "~/shared/ui/layout";
import { SeverityMark } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";
import {
  draftFixPrompt,
  FIX_MODES,
  type FixMode,
  type FixPrompt,
  fixVersionsQuery,
  relatedQuery,
  saveFixPrompt,
  toMarkdown,
} from "./fix-prompt";
import type { FindingRecordDetail } from "./queries";

/** A prompt for a person or a coding agent. BugPilot itself never changes the code. */
export function FixPanel({ finding }: { finding: FindingRecordDetail }) {
  const [others, setOthers] = useState<string[]>([]);
  const { data: related } = useQuery(relatedQuery(finding.id));
  const ids = [finding.id, ...others];
  return (
    <Panel id="fix" className="scroll-mt-6">
      <PanelHeader
        title="Fix with AI"
        description="Give this to a coding agent or a developer. BugPilot does not change your code."
      />
      <div className="grid gap-4 p-5 sm:p-6">
        {related && related.length > 0 && (
          <fieldset className="grid gap-2">
            <legend className="mb-2 font-medium">
              Fix together with (optional)
            </legend>
            {related.map((item) => (
              <Choice
                key={item.id}
                kind="checkbox"
                checked={others.includes(item.id)}
                onChange={(event) =>
                  setOthers((before) =>
                    event.target.checked
                      ? [...before, item.id]
                      : before.filter((id) => id !== item.id),
                  )
                }
                label={
                  <span className="flex flex-wrap items-baseline gap-x-3 font-normal">
                    {item.title}
                    <SeverityMark severity={item.severity} />
                  </span>
                }
              />
            ))}
          </fieldset>
        )}
        <PromptLoader key={ids.join()} ids={ids} name={finding.id} />
      </div>
    </Panel>
  );
}

type Shown = { mode: FixMode; text: string; version?: FixPrompt };

/** Starts with the latest stored version, or with a new draft when there is none. */
function PromptLoader({ ids, name }: { ids: string[]; name: string }) {
  const versions = useQuery(fixVersionsQuery(ids));
  const draft = useQuery({
    queryKey: ["fix-prompts", "draft", ids],
    queryFn: () => draftFixPrompt(ids, "detailed"),
    enabled: versions.data?.length === 0,
  });
  const error = versions.error ?? draft.error;
  if (error) return <Notice tone="error">{error.message}</Notice>;
  const latest = versions.data?.[0];
  const initial: Shown | undefined = latest
    ? { mode: latest.mode, text: latest.text, version: latest }
    : draft.data;
  if (!versions.data || !initial) return <Skeleton className="h-96" />;
  return (
    <PromptEditor
      ids={ids}
      name={name}
      initial={initial}
      versions={versions.data}
    />
  );
}

function PromptEditor({
  ids,
  name,
  initial,
  versions,
}: {
  ids: string[];
  name: string;
  initial: Shown;
  versions: FixPrompt[];
}) {
  const client = useQueryClient();
  const mayKeep = can(useRole(), "write");
  // What Reset goes back to: the version or draft that was loaded last.
  const [loaded, setLoaded] = useState(initial);
  const [text, setText] = useState(initial.text);
  const edited = text !== loaded.text;

  const show = (next: Shown) => {
    setLoaded(next);
    setText(next.text);
  };
  const asShown = (version: FixPrompt): Shown => ({
    mode: version.mode,
    text: version.text,
    version,
  });
  /** Edits become a version before they leave the screen, so nothing is lost. */
  const keepEdits = async () => {
    if (!edited || !mayKeep) return null;
    return saveFixPrompt(ids, loaded.mode, text);
  };
  const refresh = () => client.invalidateQueries({ queryKey: ["fix-prompts"] });

  const write = useMutation({
    mutationFn: async (mode: FixMode) => {
      if (!mayKeep)
        return { kept: null, next: await draftFixPrompt(ids, mode) };
      const kept = await keepEdits();
      return { kept, next: asShown(await saveFixPrompt(ids, mode)) };
    },
    onSuccess: ({ kept, next }) => {
      show(next);
      if (kept) toast(`Your edits were kept as version ${kept.version}`);
      refresh();
    },
    onError: toastError,
  });
  const open = useMutation({
    mutationFn: async (version: FixPrompt) => {
      await keepEdits();
      return version;
    },
    onSuccess: (version) => {
      show(asShown(version));
      refresh();
    },
    onError: toastError,
  });
  /** What was given to somebody else is worth keeping. */
  const handOver = useMutation({
    mutationFn: async () => ({ sent: text, kept: await keepEdits() }),
    onSuccess: ({ sent, kept }) => {
      if (!kept) return;
      setLoaded(asShown(kept));
      // Typing may have gone on in the meantime.
      setText((now) => (now === sent ? kept.text : now));
      refresh();
    },
    onError: toastError,
  });
  const busy = write.isPending || open.isPending;

  const file = `fix-${name.slice(0, 8)}.md`;
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Kind of prompt" className="w-48">
          {(control) => (
            <Select
              {...control}
              value={loaded.mode}
              disabled={busy}
              onChange={(event) => write.mutate(event.target.value as FixMode)}
            >
              {Object.entries(FIX_MODES).map(([mode, look]) => (
                <option key={mode} value={mode}>
                  {look.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {versions.length > 0 && (
          <Field label="Version" className="w-56">
            {(control) => (
              <Select
                {...control}
                value={loaded.version?.id ?? ""}
                disabled={busy}
                onChange={(event) => {
                  const version = versions.find(
                    (item) => item.id === event.target.value,
                  );
                  if (version) open.mutate(version);
                }}
              >
                {!loaded.version && <option value="">Not stored yet</option>}
                {versions.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.version}, {item.origin} by {item.actor}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
        <p className="pb-2 text-sm text-ink-3">
          {FIX_MODES[loaded.mode].about}
        </p>
      </div>
      {loaded.mode === "investigation" && (
        <Notice>
          At least one finding is not proven, or you chose this. The prompt asks
          for an explanation and not for a change.
        </Notice>
      )}
      <Field
        label="Prompt"
        hint={
          edited ? (
            "Edited. It becomes a new version when you copy, download or regenerate it."
          ) : loaded.version ? (
            <>
              Version {loaded.version.version},{" "}
              <Time value={loaded.version.created_at} />. You can change the
              text.
            </>
          ) : (
            "You can change the text. Passwords and keys are left out."
          )
        }
      >
        {(control) => (
          <Textarea
            {...control}
            value={text}
            maxLength={60000}
            spellCheck={false}
            onChange={(event) => setText(event.target.value)}
            className="h-[28rem] font-mono text-sm"
          />
        )}
      </Field>
      <div className="flex flex-wrap gap-2">
        <CopyButton
          value={text}
          label="Copy prompt"
          onCopied={handOver.mutate}
        />
        <CopyButton
          value={toMarkdown(text)}
          label="Copy Markdown"
          onCopied={handOver.mutate}
        />
        <Button
          size="sm"
          onClick={() => {
            downloadText(file, "text/markdown", toMarkdown(text));
            handOver.mutate();
          }}
        >
          <Download aria-hidden />
          Download
        </Button>
        <Button
          size="sm"
          tone="ghost"
          disabled={!edited || busy}
          onClick={() => setText(loaded.text)}
        >
          <RotateCcw aria-hidden />
          Reset
        </Button>
        <Button
          size="sm"
          tone="ghost"
          pending={busy}
          title="Write it again from what is known now"
          onClick={() => write.mutate(loaded.mode)}
        >
          {!busy && <Sparkles aria-hidden />}
          Regenerate
        </Button>
      </div>
    </div>
  );
}
