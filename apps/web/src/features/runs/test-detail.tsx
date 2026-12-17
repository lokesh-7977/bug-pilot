import { humanize } from "~/shared/lib/format";
import { Status } from "~/shared/ui/status";
import { type RunModel, testStatus } from "./model";
import {
  artifactUrl,
  type Dataset,
  type FormInfo,
  type Outcome,
} from "./queries";

export const EXPECTATION = {
  accept: "The form should accept this",
  reject: "The form should refuse this",
  handle: "The form may take or refuse this, but must not break",
} as const;

/** Form values with the label a person sees. Values are keyed by field position. */
export function labelledValues(dataset: Dataset, form: FormInfo | undefined) {
  return Object.entries(dataset.values).map(([key, value]) => {
    const field = form?.fields.find((item) => String(item.index) === key);
    return {
      key,
      label: field?.label || field?.name || `Field ${Number(key) + 1}`,
      value,
      wrongOnPurpose:
        dataset.invalid_field !== null && String(dataset.invalid_field) === key,
    };
  });
}

export function ValueList({
  dataset,
  form,
}: {
  dataset: Dataset;
  form: FormInfo | undefined;
}) {
  return (
    <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(6rem,auto)_minmax(0,1fr)]">
      {labelledValues(dataset, form).map((item) => (
        <div key={item.key} className="contents">
          <dt className="text-ink-2">{item.label}</dt>
          <dd className="min-w-0">
            {item.value === "" ? (
              <span className="text-ink-3">Left empty</span>
            ) : (
              <span className="font-mono text-sm [overflow-wrap:anywhere]">
                {item.value}
              </span>
            )}
            {item.wrongOnPurpose && (
              <span className="ml-2 text-sm text-ink-3">
                (wrong on purpose)
              </span>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

const MESSAGES = [
  ["validation_errors", "Refused by the browser"],
  ["alert_messages", "Error shown"],
  ["status_messages", "Message shown"],
  ["page_errors", "Script error"],
  ["console_errors", "Console error"],
  ["http_errors", "Failed request"],
  ["network_failures", "Network failure"],
] as const satisfies [keyof Outcome, string][];

export function OutcomeMessages({ outcome }: { outcome: Outcome }) {
  const lines = MESSAGES.flatMap(([key, label]) =>
    (outcome[key] ?? []).map((text) => ({ id: `${key}-${text}`, label, text })),
  );
  if (!lines.length) {
    return (
      <p className="text-ink-2">
        The page showed no message and reported no error.
      </p>
    );
  }
  return (
    <ul className="grid gap-1.5">
      {lines.map((line) => (
        <li key={line.id} className="[overflow-wrap:anywhere]">
          <span className="text-ink-3">{line.label}: </span>
          {line.text}
        </li>
      ))}
    </ul>
  );
}

export function Shot({
  runId,
  name,
  alt,
}: {
  runId: string;
  name: string;
  alt: string;
}) {
  const url = artifactUrl(runId, name);
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="block max-h-72 overflow-hidden rounded-md border border-line-strong bg-tint"
    >
      <img
        src={url}
        alt={`${alt} (opens in a new tab)`}
        loading="lazy"
        className="w-full"
      />
    </a>
  );
}

export function TestDetail({
  runId,
  model,
  dataset,
}: {
  runId: string;
  model: RunModel;
  dataset: Dataset;
}) {
  const outcome = model.outcomes.get(dataset.id);
  const result = model.results.get(dataset.id);
  const form = model.forms.find((item) => item.index === dataset.form_index);
  return (
    <div className="grid gap-5">
      <div className="grid gap-1.5">
        <Status status={testStatus(model, dataset)} />
        <p className="text-ink-2">
          {EXPECTATION[dataset.expected]}. {dataset.source}.
        </p>
      </div>
      {outcome?.screenshot && (
        <Shot
          runId={runId}
          name={outcome.screenshot}
          alt={`The page after: ${dataset.title}`}
        />
      )}
      <section className="grid gap-2">
        <h3 className="font-medium">What happened</h3>
        {outcome ? (
          <OutcomeMessages outcome={outcome} />
        ) : (
          <p className="text-ink-2">
            {result?.error
              ? humanize(result.error)
              : "This test has not been run."}
          </p>
        )}
      </section>
      <section className="grid gap-2">
        <h3 className="font-medium">Values used</h3>
        <ValueList dataset={dataset} form={form} />
      </section>
    </div>
  );
}
