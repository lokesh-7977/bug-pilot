import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "~/shared/ui/button";
import { Choice, Field, Input, Select, Textarea } from "~/shared/ui/field";
import {
  type ApiRequest,
  type ApiSpec,
  type Assertion,
  type BrowserSpec,
  type BrowserStep,
  environmentsQuery,
  type Target,
} from "./queries";

/** List items need a stable identity while they are edited and moved. */
export type Keyed<T> = T & { key: number };
let next = 0;
export const keyed = <T extends object>(item: T): Keyed<T> => ({
  ...item,
  key: next++,
});

export const emptyTarget: Target = {
  role: "",
  name: "",
  label: "",
  placeholder: "",
  test_id: "",
  text: "",
  css: "",
  nth: 0,
};
export const newStep = (action: BrowserStep["action"]): Keyed<BrowserStep> =>
  keyed({ action, target: emptyTarget, value: "", fingerprint: null });
export const newRequest = (): Keyed<ApiRequest> =>
  keyed({
    name: "",
    method: "GET" as const,
    path: "/",
    query: {},
    headers: {},
    body: null,
    content_type: "json" as const,
    authenticated: true,
    login: "",
    read_only: false,
    assertions: [
      { type: "status" as const, path: "", op: "equals" as const, value: 200 },
    ],
    extract: {},
  });

/** What each step does, and which inputs it needs. */
const ACTIONS: Record<
  BrowserStep["action"],
  {
    label: string;
    target?: true;
    value?: string;
    check?: true;
    /** Works with an empty value too. */
    optional?: true;
    hint?: string;
  }
> = {
  open: { label: "Open a page", value: "Path, such as /cart" },
  click: { label: "Click", target: true },
  fill: {
    label: "Type into a field",
    target: true,
    value: "Text",
    optional: true,
  },
  select: { label: "Choose from a list", target: true, value: "Option" },
  check: { label: "Tick", target: true },
  uncheck: { label: "Untick", target: true },
  press: { label: "Press a key", target: true, value: "Key, such as Enter" },
  wait: { label: "Wait until shown", target: true },
  choose: {
    label: "Pick from a search list",
    target: true,
    value: "Option",
    hint: "For lists that open under a field while you type.",
  },
  upload: {
    label: "Upload a made-up file",
    target: true,
    value: "Kind, such as .pdf or .png",
    optional: true,
  },
  code: {
    label: "Enter a one-time code",
    target: true,
  },
  open_link: {
    label: "Open the link from an email",
    value: "Part of the link, or empty",
    optional: true,
    hint: "Needs the mailbox of the environment.",
  },
  mock: {
    label: "Answer for the server",
    hint: "Applies to later steps. Shows how the page handles that answer, and says nothing about the real server.",
  },
  forget_session: {
    label: "Forget the login",
    hint: "As if it expired. Cookies and stored data are removed.",
  },
  expect_visible: { label: "Is shown", target: true, check: true },
  expect_hidden: { label: "Is not shown", target: true, check: true },
  expect_text: {
    label: "Contains the text",
    target: true,
    value: "Expected text",
    check: true,
  },
  expect_value: {
    label: "Holds the value",
    target: true,
    value: "Expected value",
    check: true,
  },
  expect_url: {
    label: "The address contains",
    value: "Part of the address",
    check: true,
  },
  expect_title: {
    label: "The page title contains",
    value: "Part of the title",
    check: true,
  },
  expect_count: {
    label: "Appears this many times",
    target: true,
    value: "Number",
    check: true,
  },
  expect_no_errors: { label: "The page reports no errors", check: true },
  expect_new_text: {
    label: "New text appears",
    value: "Expected text",
    hint: "Anywhere on the page, after the step before it. Text that was already there does not count.",
    check: true,
  },
  expect_screenshot: {
    label: "Looks as before",
    value: "Allowed difference in %, or empty",
    check: true,
    optional: true,
  },
};
const entries = Object.entries(ACTIONS) as [
  BrowserStep["action"],
  (typeof ACTIONS)[BrowserStep["action"]],
][];

const FINDERS = {
  role: "Role and name",
  label: "Label",
  text: "Text",
  placeholder: "Placeholder",
  test_id: "Test id",
  css: "CSS selector",
} as const;
type Finder = keyof typeof FINDERS;
const ROLES = [
  "button",
  "link",
  "textbox",
  "checkbox",
  "radio",
  "combobox",
  "heading",
  "dialog",
  "alert",
  "status",
  "tab",
  "menuitem",
  "row",
  "cell",
  "img",
];

const finderOf = (target: Target): Finder =>
  (Object.keys(FINDERS) as Finder[]).find((key) => target[key]) ?? "role";

const Row = ({ children }: { children: ReactNode }) => (
  <div className="grid gap-2 sm:grid-cols-[14.5rem_minmax(0,1fr)]">
    {children}
  </div>
);

function ItemTools({
  name,
  index,
  count,
  onMove,
  onRemove,
}: {
  name: string;
  index: number;
  count: number;
  onMove: (by: number) => void;
  onRemove: () => void;
}) {
  return (
    <span className="flex">
      <Button
        tone="ghost"
        size="icon"
        aria-label={`Move ${name} up`}
        disabled={index === 0}
        onClick={() => onMove(-1)}
      >
        <ArrowUp aria-hidden />
      </Button>
      <Button
        tone="ghost"
        size="icon"
        aria-label={`Move ${name} down`}
        disabled={index === count - 1}
        onClick={() => onMove(1)}
      >
        <ArrowDown aria-hidden />
      </Button>
      <Button
        tone="ghost"
        size="icon"
        aria-label={`Remove ${name}`}
        disabled={count === 1}
        onClick={onRemove}
      >
        <Trash2 aria-hidden />
      </Button>
    </span>
  );
}

function moved<T>(items: T[], index: number, by: number) {
  const copy = [...items];
  const [item] = copy.splice(index, 1);
  if (item) copy.splice(index + by, 0, item);
  return copy;
}

export type BrowserDraft = Omit<BrowserSpec, "steps"> & {
  steps: Keyed<BrowserStep>[];
};
export type ApiDraft = Omit<ApiSpec, "requests"> & {
  requests: Keyed<ApiRequest>[];
};

export function BrowserSpecEditor({
  projectId,
  spec,
  onChange,
}: {
  projectId: string;
  spec: BrowserDraft;
  onChange: (spec: BrowserDraft) => void;
}) {
  const set = (index: number, change: Partial<BrowserStep>) =>
    onChange({
      ...spec,
      steps: spec.steps.map((item, at) =>
        // A changed step is a different element, so what it used to look like no longer counts.
        at === index ? { ...item, ...change, fingerprint: null } : item,
      ),
    });
  return (
    <div className="grid gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Start at" hint="A path on the site.">
          {(control) => (
            <Input
              {...control}
              required
              className="font-mono"
              pattern="/.*"
              title="Start with /"
              value={spec.start}
              onChange={(event) =>
                onChange({ ...spec, start: event.target.value })
              }
            />
          )}
        </Field>
        <Field label="Screen size">
          {(control) => (
            <Select
              {...control}
              value={spec.viewport}
              onChange={(event) =>
                onChange({
                  ...spec,
                  viewport: event.target.value as BrowserSpec["viewport"],
                })
              }
            >
              <option value="desktop">Desktop</option>
              <option value="tablet">Tablet</option>
              <option value="mobile">Phone</option>
            </Select>
          )}
        </Field>
        <LoginField
          projectId={projectId}
          value={spec.login}
          none="The login chosen when it runs"
          onChange={(login) => onChange({ ...spec, login })}
        />
      </div>
      <ol className="grid gap-3">
        {spec.steps.map((step, index) => {
          const action = ACTIONS[step.action];
          const finder = finderOf(step.target);
          const name = `step ${index + 1}`;
          return (
            <li
              key={step.key}
              className="grid gap-2 rounded-md border border-line-strong p-3"
            >
              <div className="flex items-center justify-between gap-3">
                <span className="font-medium">Step {index + 1}</span>
                <ItemTools
                  name={name}
                  index={index}
                  count={spec.steps.length}
                  onMove={(by) =>
                    onChange({ ...spec, steps: moved(spec.steps, index, by) })
                  }
                  onRemove={() =>
                    onChange({
                      ...spec,
                      steps: spec.steps.filter((item) => item !== step),
                    })
                  }
                />
              </div>
              <Row>
                <Select
                  aria-label={`What ${name} does`}
                  value={step.action}
                  onChange={(event) =>
                    set(index, {
                      action: event.target.value as BrowserStep["action"],
                      // A made-up answer is stored as data, which no other step can use.
                      ...(event.target.value === "mock"
                        ? { value: JSON.stringify(EMPTY_MOCK) }
                        : ["mock", "code"].includes(step.action) && {
                            value: "",
                          }),
                    })
                  }
                >
                  <optgroup label="Do">
                    {entries
                      .filter(([, item]) => !item.check)
                      .map(([key, item]) => (
                        <option key={key} value={key}>
                          {item.label}
                        </option>
                      ))}
                  </optgroup>
                  <optgroup label="Check">
                    {entries
                      .filter(([, item]) => item.check)
                      .map(([key, item]) => (
                        <option key={key} value={key}>
                          {item.label}
                        </option>
                      ))}
                  </optgroup>
                </Select>
                {action.value && (
                  <Input
                    aria-label={`${action.value}, ${name}`}
                    placeholder={action.value}
                    required={!action.optional}
                    value={step.value}
                    onChange={(event) =>
                      set(index, { value: event.target.value })
                    }
                  />
                )}
              </Row>
              {action.hint && (
                <p className="text-sm text-ink-3">{action.hint}</p>
              )}
              {step.action === "code" && (
                <CodeSource
                  name={name}
                  value={step.value}
                  onChange={(value) => set(index, { value })}
                />
              )}
              {step.action === "mock" && (
                <MockEditor
                  name={name}
                  value={step.value}
                  onChange={(value) => set(index, { value })}
                />
              )}
              {action.target && (
                <Row>
                  <Select
                    aria-label={`How to find the element, ${name}`}
                    value={finder}
                    onChange={(event) => {
                      const to = event.target.value as Finder;
                      const text =
                        finder === "role"
                          ? step.target.name
                          : step.target[finder];
                      set(index, {
                        target: {
                          ...emptyTarget,
                          ...(to === "role"
                            ? { role: "button", name: text }
                            : { [to]: text || " " }),
                        },
                      });
                    }}
                  >
                    {(Object.keys(FINDERS) as Finder[]).map((key) => (
                      <option key={key} value={key}>
                        {FINDERS[key]}
                      </option>
                    ))}
                  </Select>
                  {finder === "role" ? (
                    <div className="grid gap-2 sm:grid-cols-[9rem_minmax(0,1fr)]">
                      <Select
                        aria-label={`Role, ${name}`}
                        value={step.target.role || "button"}
                        onChange={(event) =>
                          set(index, {
                            target: {
                              ...step.target,
                              role: event.target.value,
                            },
                          })
                        }
                      >
                        {[
                          ...new Set([step.target.role || "button", ...ROLES]),
                        ].map((role) => (
                          <option key={role}>{role}</option>
                        ))}
                      </Select>
                      <Input
                        aria-label={`Name of the element, ${name}`}
                        placeholder="Name, such as Save"
                        value={step.target.name}
                        onChange={(event) =>
                          set(index, {
                            target: {
                              ...step.target,
                              role: step.target.role || "button",
                              name: event.target.value,
                            },
                          })
                        }
                      />
                    </div>
                  ) : (
                    <Input
                      aria-label={`${FINDERS[finder]}, ${name}`}
                      required
                      className={finder === "css" ? "font-mono" : undefined}
                      value={step.target[finder].trimStart()}
                      onChange={(event) =>
                        set(index, {
                          target: {
                            ...step.target,
                            // One space keeps the chosen way of finding while the box is empty.
                            [finder]: event.target.value || " ",
                          },
                        })
                      }
                    />
                  )}
                </Row>
              )}
            </li>
          );
        })}
      </ol>
      <div className="flex flex-wrap gap-2">
        <Button
          onClick={() =>
            onChange({ ...spec, steps: [...spec.steps, newStep("click")] })
          }
        >
          <Plus aria-hidden />
          Add step
        </Button>
        <Button
          onClick={() =>
            onChange({
              ...spec,
              steps: [...spec.steps, newStep("expect_visible")],
            })
          }
        >
          <Plus aria-hidden />
          Add check
        </Button>
      </div>
    </div>
  );
}

const CHECKS: Record<Assertion["type"], string> = {
  status: "Status",
  json: "Value in the answer",
  body: "Text of the answer",
  header: "Header",
  time: "Answer time",
  schema: "Shape of the answer",
};
const OPERATORS: Record<Assertion["op"], string> = {
  equals: "equals",
  not_equals: "does not equal",
  contains: "contains",
  matches: "matches pattern",
  exists: "exists",
  absent: "is missing",
  type: "has type",
  above: "is above",
  below: "is below",
  length: "has length",
};

/** 12 stays a number and true a boolean. Quotes make text of them. */
function toText(value: unknown) {
  if (typeof value !== "string")
    return value == null ? "" : JSON.stringify(value);
  try {
    JSON.parse(value);
    return JSON.stringify(value);
  } catch {
    return value;
  }
}
function fromText(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** Names and values, one pair on each line. */
const linesOf = (pairs: Record<string, unknown>) =>
  Object.entries(pairs)
    .map(([key, value]) => `${key}: ${value}`)
    .join("\n");
const pairsOf = (text: string) =>
  Object.fromEntries(
    text
      .split("\n")
      .map((line) => line.split(/:(.*)/s))
      .filter(([key]) => key?.trim())
      .map(([key = "", value = ""]) => [key.trim(), value.trim()]),
  );

export function ApiSpecEditor({
  projectId,
  spec,
  onChange,
}: {
  projectId: string;
  spec: ApiDraft;
  onChange: (spec: ApiDraft) => void;
}) {
  return (
    <div className="grid gap-4">
      <ol className="grid gap-4">
        {spec.requests.map((request, index) => (
          <li
            key={request.key}
            className="grid gap-4 rounded-md border border-line-strong p-4"
          >
            <div className="flex items-center justify-between gap-3">
              <span className="font-medium">Request {index + 1}</span>
              <ItemTools
                name={`request ${index + 1}`}
                index={index}
                count={spec.requests.length}
                onMove={(by) =>
                  onChange({
                    ...spec,
                    requests: moved(spec.requests, index, by),
                  })
                }
                onRemove={() =>
                  onChange({
                    ...spec,
                    requests: spec.requests.filter((item) => item !== request),
                  })
                }
              />
            </div>
            <RequestEditor
              projectId={projectId}
              request={request}
              onChange={(change) =>
                onChange({
                  ...spec,
                  requests: spec.requests.map((item) =>
                    item.key === request.key ? { ...item, ...change } : item,
                  ),
                })
              }
            />
          </li>
        ))}
      </ol>
      <Button
        className="justify-self-start"
        onClick={() =>
          onChange({ ...spec, requests: [...spec.requests, newRequest()] })
        }
      >
        <Plus aria-hidden />
        Add request
      </Button>
    </div>
  );
}

function RequestEditor({
  projectId,
  request,
  onChange,
}: {
  projectId: string;
  request: Keyed<ApiRequest>;
  onChange: (change: Partial<ApiRequest>) => void;
}) {
  const sendsBody = !["GET", "HEAD", "OPTIONS"].includes(request.method);
  const setCheck = (index: number, change: Partial<Assertion>) =>
    onChange({
      assertions: request.assertions.map((item, at) =>
        at === index ? { ...item, ...change } : item,
      ),
    });
  return (
    <>
      <div className="grid gap-2 sm:grid-cols-[8rem_minmax(0,1fr)]">
        <Select
          aria-label="Method"
          value={request.method}
          onChange={(event) =>
            onChange({ method: event.target.value as ApiRequest["method"] })
          }
        >
          {["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"].map(
            (method) => (
              <option key={method}>{method}</option>
            ),
          )}
        </Select>
        <Input
          aria-label="Path"
          required
          pattern="/[^/].*|/"
          title="Start with one /"
          className="font-mono"
          placeholder="/items/{{item}}"
          value={request.path}
          onChange={(event) => onChange({ path: event.target.value })}
        />
      </div>
      {sendsBody && (
        <Field label="Body" hint="JSON. Use {{name}} for a variable.">
          {(control) => (
            <Textarea
              {...control}
              spellCheck={false}
              className="font-mono text-sm"
              defaultValue={
                request.body == null
                  ? ""
                  : JSON.stringify(request.body, null, 2)
              }
              onChange={(event) => {
                const text = event.target.value.trim();
                try {
                  onChange({ body: text ? JSON.parse(text) : null });
                  event.target.setCustomValidity("");
                } catch {
                  event.target.setCustomValidity("This is not valid JSON");
                }
              }}
            />
          )}
        </Field>
      )}
      <details>
        <summary className="cursor-pointer text-ink-2">
          Query, headers, login and saved values
        </summary>
        <div className="mt-3 grid gap-4 sm:grid-cols-2">
          <Field label="Query" hint="One name: value on each line.">
            {(control) => (
              <Textarea
                {...control}
                className="min-h-16 font-mono text-sm"
                defaultValue={linesOf(request.query)}
                onChange={(event) =>
                  onChange({ query: pairsOf(event.target.value) })
                }
              />
            )}
          </Field>
          <Field
            label="Headers"
            hint="Keep secrets in the environment, as {{name}}."
          >
            {(control) => (
              <Textarea
                {...control}
                className="min-h-16 font-mono text-sm"
                defaultValue={linesOf(request.headers)}
                onChange={(event) =>
                  onChange({ headers: pairsOf(event.target.value) })
                }
              />
            )}
          </Field>
          <Field
            label="Save from the answer"
            hint="item: data.id lets later requests use {{item}}."
          >
            {(control) => (
              <Textarea
                {...control}
                className="min-h-16 font-mono text-sm"
                defaultValue={linesOf(request.extract)}
                onChange={(event) =>
                  onChange({ extract: pairsOf(event.target.value) })
                }
              />
            )}
          </Field>
          <div className="grid content-start gap-3">
            <Choice
              kind="checkbox"
              label="Send a login"
              checked={request.authenticated}
              onChange={(event) =>
                onChange({ authenticated: event.target.checked })
              }
            />
            {request.authenticated && (
              <LoginField
                projectId={projectId}
                value={request.login}
                none="The authorization secret"
                onChange={(login) => onChange({ login })}
              />
            )}
            {request.method === "POST" && (
              <Choice
                kind="checkbox"
                label="This only reads"
                hint="For searches and GraphQL queries."
                checked={request.read_only}
                onChange={(event) =>
                  onChange({ read_only: event.target.checked })
                }
              />
            )}
          </div>
        </div>
      </details>
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 font-medium">Checks</legend>
        {request.assertions.map((item, index) => (
          <CheckRow
            // biome-ignore lint/suspicious/noArrayIndexKey: inputs are controlled, so position is enough
            key={index}
            item={item}
            onChange={(change) => setCheck(index, change)}
            onRemove={() =>
              onChange({
                assertions: request.assertions.filter((_, at) => at !== index),
              })
            }
          />
        ))}
        <Button
          size="sm"
          className="justify-self-start"
          onClick={() =>
            onChange({
              assertions: [
                ...request.assertions,
                { type: "json", path: "", op: "exists", value: null },
              ],
            })
          }
        >
          <Plus aria-hidden />
          Add check
        </Button>
      </fieldset>
    </>
  );
}

function CheckRow({
  item,
  onChange,
  onRemove,
}: {
  item: Assertion;
  onChange: (change: Partial<Assertion>) => void;
  onRemove: () => void;
}) {
  const named = item.type === "json" || item.type === "header";
  const compares = named || item.type === "body";
  const valued = !compares || !["exists", "absent"].includes(item.op);
  const numeric = item.type === "time";
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select
        aria-label="What to check"
        className="w-44"
        value={item.type}
        disabled={item.type === "schema"}
        onChange={(event) => {
          const type = event.target.value as Assertion["type"];
          onChange({
            type,
            path: "",
            op: type === "body" ? "contains" : "equals",
            value: type === "time" ? 1000 : type === "status" ? 200 : "",
          });
        }}
      >
        {(Object.keys(CHECKS) as Assertion["type"][])
          .filter((type) => type !== "schema" || item.type === "schema")
          .map((type) => (
            <option key={type} value={type}>
              {CHECKS[type]}
            </option>
          ))}
      </Select>
      {named && (
        <Input
          aria-label={item.type === "json" ? "Where in the answer" : "Header"}
          placeholder={item.type === "json" ? "items[0].id" : "content-type"}
          className="w-40 font-mono"
          required={item.type === "header"}
          value={item.path}
          onChange={(event) => onChange({ path: event.target.value })}
        />
      )}
      {compares && (
        <Select
          aria-label="Comparison"
          className="w-40"
          value={item.op}
          onChange={(event) =>
            onChange({ op: event.target.value as Assertion["op"] })
          }
        >
          {(Object.keys(OPERATORS) as Assertion["op"][]).map((op) => (
            <option key={op} value={op}>
              {OPERATORS[op]}
            </option>
          ))}
        </Select>
      )}
      {item.type === "schema" ? (
        <span className="flex-1 text-ink-2">matches the specification</span>
      ) : (
        valued && (
          <Input
            aria-label={numeric ? "Below, in milliseconds" : "Expected"}
            className="w-40 flex-1"
            type={numeric ? "number" : "text"}
            min={numeric ? 1 : undefined}
            required
            placeholder={item.type === "status" ? "200, 2xx or 400,422" : ""}
            defaultValue={
              item.type === "status" ? String(item.value) : toText(item.value)
            }
            key={item.type}
            onChange={(event) =>
              onChange({
                value:
                  item.type === "status" || item.type === "body"
                    ? event.target.value
                    : fromText(event.target.value),
              })
            }
          />
        )
      )}
      {numeric && <span className="text-ink-2">ms at most</span>}
      <Button
        tone="ghost"
        size="icon"
        aria-label={`Remove the check of ${CHECKS[item.type].toLowerCase()}`}
        onClick={onRemove}
      >
        <Trash2 aria-hidden />
      </Button>
    </div>
  );
}

/** Logins are set up for each environment. A test names one, so it works in all of them. */
function LoginField({
  projectId,
  value,
  none,
  onChange,
}: {
  projectId: string;
  value: string;
  none: string;
  onChange: (value: string) => void;
}) {
  const { data = [] } = useQuery(environmentsQuery(projectId));
  const names = [
    ...new Set([
      ...data.flatMap((item) => item.logins.map((login) => login.name)),
      ...(value ? [value] : []),
    ]),
  ].sort();
  return (
    <Field
      label="Signed in as"
      hint={
        names.length
          ? undefined
          : "Add logins to an environment to test as different users."
      }
    >
      {(control) => (
        <Select
          {...control}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">{none}</option>
          {names.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </Select>
      )}
    </Field>
  );
}

/** Stored as `person:question` or `authenticator:secret`. Empty reads the mailbox. */
function CodeSource({
  name,
  value,
  onChange,
}: {
  name: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const [, source = "", detail = ""] =
    value.match(/^(person|authenticator):?(.*)$/s) ?? [];
  return (
    <Row>
      <Select
        aria-label={`Where the code comes from, ${name}`}
        value={source}
        onChange={(event) =>
          onChange(event.target.value ? `${event.target.value}:` : "")
        }
      >
        <option value="">Test mailbox</option>
        <option value="authenticator">Authenticator app</option>
        <option value="person">Ask a person</option>
      </Select>
      {source ? (
        <Input
          aria-label={
            source === "person"
              ? `What to ask, ${name}`
              : `Name of the secret, ${name}`
          }
          placeholder={
            source === "person"
              ? "Code sent to the test phone"
              : "Name of the secret that holds the setup key"
          }
          required={source === "authenticator"}
          value={detail}
          onChange={(event) => onChange(`${source}:${event.target.value}`)}
        />
      ) : (
        <p className="self-center text-sm text-ink-3">
          Set up the mailbox in the environment.
        </p>
      )}
    </Row>
  );
}

type Mock = {
  url: string;
  method: string;
  status: number;
  body?: unknown;
  fail: boolean;
  delay_ms: number;
};
const EMPTY_MOCK: Mock = {
  url: "",
  method: "",
  status: 500,
  fail: false,
  delay_ms: 0,
};
const readMock = (value: string): Mock => {
  try {
    return { ...EMPTY_MOCK, ...JSON.parse(value) };
  } catch {
    return EMPTY_MOCK;
  }
};

function MockEditor({
  name,
  value,
  onChange,
}: {
  name: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const mock = readMock(value);
  const set = (change: Partial<Mock>) =>
    onChange(JSON.stringify({ ...mock, ...change }));
  return (
    <div className="grid gap-3">
      <div className="grid gap-2 sm:grid-cols-[8rem_minmax(0,1fr)]">
        <Select
          aria-label={`Method, ${name}`}
          value={mock.method}
          onChange={(event) => set({ method: event.target.value })}
        >
          <option value="">Any method</option>
          {["GET", "POST", "PUT", "PATCH", "DELETE"].map((method) => (
            <option key={method}>{method}</option>
          ))}
        </Select>
        <Input
          aria-label={`Part of the request address, ${name}`}
          placeholder="Part of the address, such as /api/orders"
          className="font-mono"
          required
          value={mock.url}
          onChange={(event) => set({ url: event.target.value })}
        />
      </div>
      <Choice
        kind="checkbox"
        label="Break the connection instead of answering"
        checked={mock.fail}
        onChange={(event) => set({ fail: event.target.checked })}
      />
      <div className="grid gap-3 sm:grid-cols-2">
        {!mock.fail && (
          <Field label="Status">
            {(control) => (
              <Input
                {...control}
                type="number"
                min={200}
                max={599}
                required
                value={mock.status || ""}
                onChange={(event) =>
                  set({ status: Number(event.target.value) })
                }
              />
            )}
          </Field>
        )}
        <Field label="Wait first (ms)">
          {(control) => (
            <Input
              {...control}
              type="number"
              min={0}
              max={20000}
              value={mock.delay_ms}
              onChange={(event) =>
                set({ delay_ms: Number(event.target.value) })
              }
            />
          )}
        </Field>
      </div>
      {!mock.fail && (
        <Field label="Answer (optional)" hint="JSON.">
          {(control) => (
            <Textarea
              {...control}
              spellCheck={false}
              className="min-h-16 font-mono text-sm"
              defaultValue={
                mock.body == null ? "" : JSON.stringify(mock.body, null, 2)
              }
              onChange={(event) => {
                const text = event.target.value.trim();
                try {
                  set({ body: text ? JSON.parse(text) : null });
                  event.target.setCustomValidity("");
                } catch {
                  event.target.setCustomValidity("This is not valid JSON");
                }
              }}
            />
          )}
        </Field>
      )}
    </div>
  );
}
