import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, X } from "lucide-react";
import type { Schemas } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Field, Select } from "~/shared/ui/field";
import { testsQuery } from "./queries";

export type Hooks = Required<Schemas["Hooks"]>;
export const hooksOf = (value?: Schemas["Hooks"]): Hooks => ({
  setup: value?.setup ?? [],
  cleanup: value?.cleanup ?? [],
});

/** Saved tests that run before and after. The order matters, so they can be moved. */
export function HooksField({
  projectId,
  value,
  onChange,
  hint,
  except,
}: {
  projectId: string;
  value: Hooks;
  onChange: (value: Hooks) => void;
  hint: string;
  /** A test cannot prepare itself. */
  except?: string;
}) {
  const { data: tests = [] } = useQuery(testsQuery(projectId));
  const usable = tests.filter(
    (item) => item.id !== except && item.status === "approved",
  );
  return (
    <fieldset className="grid gap-3">
      <legend className="font-medium">Before and after</legend>
      <p className="text-sm text-ink-3">{hint}</p>
      <div className="grid gap-4 sm:grid-cols-2">
        {(
          [
            ["setup", "Run before"],
            ["cleanup", "Always run after"],
          ] as const
        ).map(([stage, label]) => {
          const chosen = value[stage];
          const set = (ids: string[]) => onChange({ ...value, [stage]: ids });
          return (
            <div key={stage} className="grid content-start gap-2">
              <Field label={label}>
                {(control) => (
                  <Select
                    {...control}
                    value=""
                    disabled={!usable.length || chosen.length >= 10}
                    onChange={(event) => set([...chosen, event.target.value])}
                  >
                    <option value="">
                      {usable.length ? "Add a saved test" : "No approved tests"}
                    </option>
                    {usable
                      .filter((item) => !chosen.includes(item.id))
                      .map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.title}
                        </option>
                      ))}
                  </Select>
                )}
              </Field>
              {chosen.length > 0 && (
                <ol className="grid gap-1">
                  {chosen.map((id, index) => {
                    const title =
                      tests.find((item) => item.id === id)?.title ??
                      "A deleted test";
                    return (
                      <li
                        key={id}
                        className="flex items-center gap-1 rounded-sm bg-tint pl-2.5"
                      >
                        <span className="min-w-0 flex-1 truncate" title={title}>
                          {title}
                        </span>
                        {index > 0 && (
                          <Button
                            tone="ghost"
                            size="icon"
                            aria-label={`Move ${title} up`}
                            onClick={() => set(swap(chosen, index, index - 1))}
                          >
                            <ArrowUp aria-hidden />
                          </Button>
                        )}
                        {index < chosen.length - 1 && (
                          <Button
                            tone="ghost"
                            size="icon"
                            aria-label={`Move ${title} down`}
                            onClick={() => set(swap(chosen, index, index + 1))}
                          >
                            <ArrowDown aria-hidden />
                          </Button>
                        )}
                        <Button
                          tone="ghost"
                          size="icon"
                          aria-label={`Remove ${title}`}
                          onClick={() => set(chosen.filter((i) => i !== id))}
                        >
                          <X aria-hidden />
                        </Button>
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}

function swap(items: string[], from: number, to: number) {
  const copy = [...items];
  [copy[from], copy[to]] = [copy[to] as string, copy[from] as string];
  return copy;
}
