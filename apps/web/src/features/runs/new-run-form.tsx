import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { ChevronRight } from "lucide-react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { type Project, savedLoginsQuery } from "~/features/projects/queries";
import { loginName } from "~/features/projects/saved-logins-panel";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { formatUsd } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Choice, Field, Input, Select, Textarea } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { formatDateTime } from "~/shared/ui/time";
import { CHECK_KEYS, CHECKS } from "./checks";
import { refreshRuns } from "./queries";

const limit = (min: number, max: number, unit: string) =>
  z
    .number({ error: "Enter a number" })
    .int("Use a whole number")
    .min(min, `At least ${min} ${unit}`)
    .max(max, `At most ${max} ${unit}`);

const linesOf = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

/** A full test goes everywhere. These only stop a site that has no end. */
const WHOLE_SITE = { seconds: 3600, pages: 80, tests: 150 };
const WHOLE_SITE_GOAL =
  "Test the whole website: every page, every button, every field and every form";

const Form = z
  .object({
    objective: z
      .string()
      .trim()
      .min(5, "Say in a few words what you want to know")
      .max(2000, "Use at most 2,000 characters"),
    mode: z.enum(["pages", "forms"]),
    permission: z.boolean(),
    focus: z.string().trim().max(1000, "Use at most 1,000 characters"),
    checks: z.array(z.enum(CHECK_KEYS)),
    explore: z.boolean(),
    login: z.string(),
    ask: z.boolean(),
    trace: z.boolean(),
    goOn: z.boolean(),
    skip: z.string().superRefine((value, context) => {
      const wrong = linesOf(value).find((line) => !/^\/\S+$/.test(line));
      if (wrong)
        context.addIssue({
          code: "custom",
          message: `Write “${wrong}” as a path, such as /admin`,
        });
    }),
    browsers: z.string(),
    seconds: limit(10, 3600, "seconds"),
    pages: limit(1, 100, "pages"),
    tests: limit(1, 200, "tests"),
    cost: z
      .number({ error: "Enter an amount" })
      .positive("Enter more than zero")
      .max(10),
  })
  .superRefine((value, context) => {
    if (value.mode === "forms" && !value.permission) {
      context.addIssue({
        code: "custom",
        path: ["permission"],
        message: "Confirm this before BugPilot submits anything",
      });
    }
    if (value.mode === "pages" && value.checks.length === 0) {
      context.addIssue({
        code: "custom",
        path: ["checks"],
        message: "Choose at least one check",
      });
    }
    if (value.focus && value.focus.length < 3) {
      context.addIssue({
        code: "custom",
        path: ["focus"],
        message: "Use at least 3 characters",
      });
    }
  });
type Values = z.infer<typeof Form>;

const requestFrom = (
  project_id: string,
  value: Values,
  whole: boolean,
): Schemas["RunRequest"] => ({
  project_id,
  objective: value.objective,
  authorize_synthetic_submissions: value.mode === "forms",
  whole_site: whole,
  focus_behavior: value.focus || null,
  audits: value.checks,
  explore_controls: value.explore,
  credential_reference: value.login || null,
  ask_sign_in: value.ask,
  capture_trace: value.trace,
  continue_after_unfinished: value.goOn,
  exclude_paths: linesOf(value.skip),
  concurrency: Number(value.browsers),
  // The API fills in every limit that is not sent.
  budget: {
    max_seconds: value.seconds,
    max_pages: value.pages,
    max_scenarios: value.tests,
    max_cost_usd: value.cost,
    // Enough steps to check every page in each size, look at its links and repeat what was found.
    max_tools: whole ? 10_000 : 80 + value.pages * 25 + value.tests * 10,
    max_candidate_findings: whole ? 200 : 30,
  } as Schemas["Budget"],
  seed: 42,
});

/** `full` is one clear choice. `custom` shows every setting. */
export function NewRunForm({
  project,
  setup,
  mode: preset,
}: {
  project: Project;
  setup: Schemas["Capabilities"];
  mode: "full" | "custom";
}) {
  const whole = preset === "full";
  const navigate = useNavigate();
  const client = useQueryClient();
  const { register, handleSubmit, watch, formState } = useForm<Values>({
    resolver: zodResolver(Form),
    defaultValues: {
      objective: whole ? WHOLE_SITE_GOAL : "",
      mode: whole ? "forms" : "pages",
      permission: false,
      focus: "",
      checks: CHECK_KEYS,
      explore: true,
      login: "",
      ask: setup.saved_sessions,
      trace: false,
      goOn: false,
      skip: "",
      browsers: "2",
      ...(whole ? WHOLE_SITE : { seconds: 300, pages: 8, tests: 8 }),
      cost: Math.min(0.1, setup.max_run_cost_usd),
    },
  });
  const { errors } = formState;
  const mode = watch("mode");
  const logins = useQuery({
    ...savedLoginsQuery(project.id),
    enabled: setup.saved_sessions,
  });

  const start = useMutation({
    mutationFn: (values: Values) =>
      unwrap(
        api.POST("/runs", { body: requestFrom(project.id, values, whole) }),
      ),
    onSuccess: async (run) => {
      void refreshRuns(client);
      await navigate({ to: "/runs/$runId", params: { runId: run.id } });
    },
  });

  return (
    <form
      noValidate
      className="grid gap-8"
      onSubmit={handleSubmit((values) => start.mutate(values))}
    >
      {whole ? (
        <Notice>
          BugPilot goes through the site like a person would: it opens every
          kind of page, clicks menus, tabs and buttons, uses every filter and
          field, and fills in and submits each form as soon as it opens. You can
          watch each click on the Live tab. It never deletes, pays, sends,
          approves or signs out, and it does not overwrite records that already
          exist. A large site can take up to an hour.
        </Notice>
      ) : (
        <Field
          label="What do you want to know?"
          error={errors.objective?.message}
        >
          {(control) => (
            <Textarea
              {...control}
              {...register("objective")}
              placeholder="Check that people can sign up, and that the form refuses bad input."
            />
          )}
        </Field>
      )}

      <fieldset className="grid gap-3">
        <legend className="mb-2 font-medium">
          {preset === "custom" ? "How far may BugPilot go?" : "Permission"}
        </legend>
        {preset === "custom" && (
          <>
            <Choice
              kind="radio"
              boxed
              value="pages"
              label="Look at pages"
              hint="Opens pages, menus and tabs, and runs the checks below. Submits nothing and uses no AI model."
              {...register("mode")}
            />
            <Choice
              kind="radio"
              boxed
              value="forms"
              disabled={!setup.form_testing}
              label="Look at pages and test forms"
              hint={
                setup.form_testing
                  ? `Also fills in and submits forms with made-up data. Uses ${setup.model}.`
                  : "Needs an AI model, which is not set up here. Settings shows what is missing."
              }
              {...register("mode")}
            />
          </>
        )}
        {mode === "forms" && (
          <div className="grid gap-1.5 rounded-lg bg-blocked-wash p-4">
            <Choice
              kind="checkbox"
              label="I am allowed to send test data to this site"
              hint="Submitted forms can create real accounts, messages or orders there. Use a test site or a test account."
              aria-invalid={errors.permission ? true : undefined}
              {...register("permission")}
            />
            {errors.permission && (
              <p role="alert" className="pl-7 text-sm text-fail-ink">
                {errors.permission.message}
              </p>
            )}
          </div>
        )}
      </fieldset>

      {mode === "forms" && (
        <Field
          label="Anything it should look at closely? (optional)"
          error={errors.focus?.message}
        >
          {(control) => (
            <Input
              {...control}
              {...register("focus")}
              placeholder="Password rules on the sign-up form"
            />
          )}
        </Field>
      )}

      {setup.saved_sessions && (
        <Choice
          kind="checkbox"
          label="Ask me to sign in when the site needs it"
          hint="You sign in yourself in the live browser. The run waits up to 5 minutes, so stay on its page."
          {...register("ask")}
        />
      )}

      {preset === "custom" && (
        <fieldset>
          <legend className="mb-3 font-medium">Page checks</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {CHECK_KEYS.map((key) => (
              <Choice
                key={key}
                kind="checkbox"
                value={key}
                label={CHECKS[key].label}
                hint={CHECKS[key].hint}
                {...register("checks")}
              />
            ))}
          </div>
          {errors.checks && (
            <p role="alert" className="mt-2 text-sm text-fail-ink">
              {errors.checks.message}
            </p>
          )}
        </fieldset>
      )}

      <details className="group rounded-lg border border-line">
        <summary className="flex list-none items-center gap-2 rounded-lg px-4 py-3 font-medium hover:bg-tint/60">
          <ChevronRight
            className="size-4 transition-transform group-open:rotate-90"
            aria-hidden
          />
          Login, limits and recording
        </summary>
        <div className="grid gap-6 border-t border-line p-4">
          <Field
            label="Start signed in"
            hint={
              !setup.saved_sessions
                ? "Saved logins are turned off on this installation."
                : logins.data?.length
                  ? undefined
                  : "This project has no saved logins. Add one on its page."
            }
          >
            {(control) => (
              <Select
                {...control}
                disabled={!logins.data?.length}
                {...register("login")}
              >
                <option value="">No, open the site as a visitor</option>
                {logins.data?.map((item) => (
                  <option
                    key={item.credential_reference}
                    value={item.credential_reference}
                  >
                    {loginName(item.credential_reference)}, saved{" "}
                    {formatDateTime(item.created_at)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Time limit (seconds)" error={errors.seconds?.message}>
              {(control) => (
                <Input
                  {...control}
                  type="number"
                  {...register("seconds", { valueAsNumber: true })}
                />
              )}
            </Field>
            <Field label="Most pages to open" error={errors.pages?.message}>
              {(control) => (
                <Input
                  {...control}
                  type="number"
                  {...register("pages", { valueAsNumber: true })}
                />
              )}
            </Field>
            {mode === "forms" && (
              <>
                <Field label="Most tests to run" error={errors.tests?.message}>
                  {(control) => (
                    <Input
                      {...control}
                      type="number"
                      {...register("tests", { valueAsNumber: true })}
                    />
                  )}
                </Field>
                {!whole && (
                  <Field
                    label="Most to spend on the model (USD)"
                    hint={`This installation allows up to ${formatUsd(setup.max_run_cost_usd)} per run.`}
                    error={errors.cost?.message}
                  >
                    {(control) => (
                      <Input
                        {...control}
                        type="number"
                        step="0.01"
                        {...register("cost", { valueAsNumber: true })}
                      />
                    )}
                  </Field>
                )}
              </>
            )}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Pages to skip"
              hint="One path on each line. Everything below it is skipped too, and * stands for anything."
              error={errors.skip?.message}
            >
              {(control) => (
                <Textarea
                  {...control}
                  className="min-h-16 font-mono text-sm"
                  placeholder={"/admin\n/*/delete"}
                  {...register("skip")}
                />
              )}
            </Field>
            <Field
              label="Browsers at the same time"
              hint="For page checks. More are faster, and put more load on the site."
            >
              {(control) => (
                <Select {...control} {...register("browsers")}>
                  {[1, 2, 3, 4].map((count) => (
                    <option key={count}>{count}</option>
                  ))}
                </Select>
              )}
            </Field>
          </div>
          <div className="grid gap-3">
            <Choice
              kind="checkbox"
              label="Open menus, tabs and dialogs"
              hint="Finds pages and forms that are hidden at first. Nothing is sent while looking."
              {...register("explore")}
            />
            {mode === "forms" && (
              <Choice
                kind="checkbox"
                label="Go on when a flow cannot be finished"
                hint="Flows are tested one at a time, each to its end. Without this, the run stops at a flow that it cannot finish."
                {...register("goOn")}
              />
            )}
            <Choice
              kind="checkbox"
              label="Save a Playwright trace for each bug"
              hint="For developers. Bugs that can be seen happening always get a video. No trace is saved when a run is signed in."
              {...register("trace")}
            />
          </div>
        </div>
      </details>

      {start.error && <Notice tone="error">{start.error.message}</Notice>}
      <Button
        type="submit"
        tone="solid"
        size="lg"
        className="justify-self-start"
        pending={start.isPending || start.isSuccess}
      >
        Start run
      </Button>
    </form>
  );
}
