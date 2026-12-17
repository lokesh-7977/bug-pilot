import { type FormEvent, useState } from "react";
import type { Schemas } from "~/shared/api/client";
import { humanize } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Choice, Field, Input, Select } from "~/shared/ui/field";
import { Notice, Panel } from "~/shared/ui/layout";
import { type Hooks, HooksField, hooksOf } from "./hooks-field";
import type { TestDetail, TestSpec } from "./queries";
import {
  type ApiDraft,
  ApiSpecEditor,
  type BrowserDraft,
  BrowserSpecEditor,
  keyed,
  newRequest,
  newStep,
} from "./spec-editor";

export type TestValues = {
  title: string;
  feature: string;
  priority: Schemas["CaseInput"]["priority"];
  hooks: Hooks;
  spec: TestSpec;
};

const PRIORITIES: NonNullable<TestValues["priority"]>[] = [
  "critical",
  "high",
  "medium",
  "low",
];

type Draft =
  BrowserDraft | ApiDraft | Extract<TestSpec, { kind: "form" | "page" }>;

const blank = (kind: "browser" | "api"): Draft =>
  kind === "browser"
    ? {
        kind,
        start: "/",
        viewport: "desktop",
        login: "",
        steps: [newStep("expect_visible")],
      }
    : { kind, requests: [newRequest()] };

function toDraft(spec: TestSpec): Draft {
  if (spec.kind === "browser") return { ...spec, steps: spec.steps.map(keyed) };
  if (spec.kind === "api")
    return { ...spec, requests: spec.requests.map(keyed) };
  return spec;
}

function toSpec(draft: Draft): TestSpec {
  if (draft.kind === "browser")
    return {
      ...draft,
      steps: draft.steps.map(({ key: _, ...step }) => ({
        ...step,
        target: {
          ...step.target,
          label: step.target.label.trim(),
          text: step.target.text.trim(),
          placeholder: step.target.placeholder.trim(),
          test_id: step.target.test_id.trim(),
          css: step.target.css.trim(),
        },
      })),
    };
  if (draft.kind === "api")
    return {
      ...draft,
      requests: draft.requests.map(({ key: _, ...request }) => request),
    };
  return draft;
}

export function TestForm({
  projectId,
  test,
  pending,
  error,
  onSave,
  onCancel,
}: {
  projectId: string;
  test?: TestDetail;
  pending: boolean;
  error?: string;
  onSave: (values: TestValues) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<Draft>(() =>
    test ? toDraft(test.spec) : blank("browser"),
  );
  const [hooks, setHooks] = useState(() => hooksOf(test?.hooks));
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    onSave({
      title: String(values.get("title")).trim(),
      feature: String(values.get("feature")).trim(),
      priority: String(values.get("priority")) as TestValues["priority"],
      hooks,
      spec: toSpec(draft),
    });
  };
  const checks =
    draft.kind === "browser"
      ? draft.steps.some((step) => step.action.startsWith("expect_"))
      : draft.kind === "api"
        ? draft.requests.some((request) => request.assertions.length > 0)
        : true;

  return (
    <form onSubmit={submit} className="grid gap-6">
      <Panel className="grid gap-4 p-5">
        <Field label="Title" hint="Say what must be true.">
          {(control) => (
            <Input
              {...control}
              name="title"
              required
              maxLength={200}
              defaultValue={test?.title}
              placeholder="A coupon can be used only once"
            />
          )}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Feature (optional)">
            {(control) => (
              <Input
                {...control}
                name="feature"
                maxLength={120}
                defaultValue={test?.feature}
                placeholder="Checkout"
              />
            )}
          </Field>
          <Field label="Priority">
            {(control) => (
              <Select
                {...control}
                name="priority"
                defaultValue={test?.priority ?? "medium"}
              >
                {PRIORITIES.map((value) => (
                  <option key={value} value={value}>
                    {humanize(value)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        {!test && (
          <fieldset className="grid gap-3 sm:grid-cols-2">
            <legend className="mb-1.5 font-medium">How it tests</legend>
            <Choice
              kind="radio"
              boxed
              name="kind"
              label="In a browser"
              hint="Click and type like a visitor, then check the page."
              checked={draft.kind === "browser"}
              onChange={() => setDraft(blank("browser"))}
            />
            <Choice
              kind="radio"
              boxed
              name="kind"
              label="Through the API"
              hint="Send requests and check the answers."
              checked={draft.kind === "api"}
              onChange={() => setDraft(blank("api"))}
            />
          </fieldset>
        )}
      </Panel>
      <Panel className="grid gap-4 p-5">
        {draft.kind === "browser" ? (
          <BrowserSpecEditor
            projectId={projectId}
            spec={draft}
            onChange={setDraft}
          />
        ) : draft.kind === "api" ? (
          <ApiSpecEditor
            projectId={projectId}
            spec={draft}
            onChange={setDraft}
          />
        ) : (
          <p className="text-ink-2">
            BugPilot recorded these steps from a finding, so they cannot be
            edited here.
          </p>
        )}
      </Panel>
      <Panel className="p-5">
        <HooksField
          projectId={projectId}
          value={hooks}
          onChange={setHooks}
          except={test?.id}
          hint="Around this test only. Values that a test before saves can be used here as {{name}}."
        />
      </Panel>
      {!checks && (
        <Notice tone="warning">
          This test checks nothing yet, so it can never pass. Add a check.
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex justify-end gap-2">
        <Button onClick={onCancel}>Cancel</Button>
        <Button type="submit" tone="solid" pending={pending}>
          Save test
        </Button>
      </div>
    </form>
  );
}
