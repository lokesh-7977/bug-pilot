import { humanize } from "~/shared/lib/format";
import { Code } from "~/shared/ui/layout";
import type { Assertion, BrowserStep, Target, TestSpec } from "./queries";

function nameOf(target: Target) {
  if (target.role) return `${target.role} “${target.name}”`;
  const value =
    target.label ||
    target.placeholder ||
    target.test_id ||
    target.text ||
    target.css;
  return value ? `“${value}”` : "the page";
}

function sentence({ action, target, value }: BrowserStep) {
  const where = nameOf(target);
  const sentences: Record<BrowserStep["action"], string> = {
    open: `Open ${value}`,
    click: `Click ${where}`,
    fill: `Type “${value}” into ${where}`,
    select: `Choose “${value}” in ${where}`,
    check: `Tick ${where}`,
    uncheck: `Untick ${where}`,
    press: `Press ${value} in ${where}`,
    wait: `Wait until ${where} is shown`,
    choose: `Pick “${value}” from ${where}`,
    upload: `Choose a made-up ${value || "text"} file in ${where}`,
    code: `Enter the one-time code ${value.startsWith("person") ? "that a person gives " : value.startsWith("authenticator") ? "of the authenticator app " : "from the mailbox "}in ${where}`,
    open_link: "Open the link from the message",
    mock: `Answer for the server: ${value}`,
    forget_session: "Forget the login, as if it expired",
    expect_visible: `${where} is shown`,
    expect_hidden: `${where} is not shown`,
    expect_text: `${where} contains “${value}”`,
    expect_value: `${where} holds “${value}”`,
    expect_url: `The address contains ${value}`,
    expect_title: `The page title contains “${value}”`,
    expect_count: `${where} appears ${value} times`,
    expect_no_errors: "The page reports no errors",
    expect_new_text: `“${value}” appears`,
    expect_screenshot: "The page looks as it did before",
  };
  return sentences[action];
}

function checkText({ type, path, op, value }: Assertion) {
  const operator = op.replace("_", " ");
  const expected = ["exists", "absent"].includes(op)
    ? operator
    : `${operator} ${JSON.stringify(value)}`;
  switch (type) {
    case "status":
      return `Status is ${value}`;
    case "time":
      return `Answers within ${value} ms`;
    case "schema":
      return "The answer has the shape in the specification";
    case "header":
      return `Header ${path} ${expected}`;
    case "body":
      return `The answer ${expected}`;
    default:
      return `${path || "The answer"} ${expected}`;
  }
}

/** A saved test in words. */
export function SpecSummary({ spec }: { spec: TestSpec }) {
  if (spec.kind === "browser") {
    return (
      <div className="grid gap-3">
        <p>
          Start at <Code>{spec.start}</Code> on a {spec.viewport} screen
          {spec.login && <>, signed in as {spec.login}</>}
        </p>
        <ol className="grid gap-2">
          {spec.steps.map((step, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: steps are a fixed sequence
            <li key={index} className="flex gap-3">
              <span className="w-5 shrink-0 text-right font-mono text-sm text-ink-3">
                {index + 1}
              </span>
              <span className="[overflow-wrap:anywhere]">
                {step.action.startsWith("expect_") && (
                  <span className="font-medium">Check: </span>
                )}
                {sentence(step)}
              </span>
            </li>
          ))}
        </ol>
      </div>
    );
  }
  if (spec.kind === "api") {
    return (
      <ol className="grid gap-5">
        {spec.requests.map((request, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: requests are a fixed sequence
          <li key={index} className="grid gap-2">
            <Code className="justify-self-start">
              {request.method} {request.path}
            </Code>
            {request.body != null && (
              <pre className="max-h-60 overflow-auto rounded-sm bg-tint p-3 font-mono text-sm">
                {JSON.stringify(request.body, null, 2)}
              </pre>
            )}
            <ul className="grid list-disc gap-1 pl-5 marker:text-ink-3">
              {request.assertions.map((item) => (
                <li key={item.type + item.path + item.op}>{checkText(item)}</li>
              ))}
              {!request.authenticated && <li>Sent without a login</li>}
              {request.login && <li>Sent as {request.login}</li>}
              {Object.entries(request.extract).map(([name, path]) => (
                <li key={name}>
                  Keeps {path} as <Code>{`{{${name}}}`}</Code>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    );
  }
  if (spec.kind === "form") {
    return (
      <div className="grid gap-2">
        <p>
          Open <Code>{spec.path}</Code> and fill in form {spec.form_index + 1}{" "}
          with the recorded values
        </p>
        <p>
          <span className="font-medium">Check: </span>
          the form refuses the wrong value. {spec.requirement}
        </p>
      </div>
    );
  }
  return (
    <div className="grid gap-2">
      <p>
        Open <Code>{spec.path}</Code> on a {spec.viewport} screen
      </p>
      <p>
        <span className="font-medium">Check: </span>
        {humanize(spec.rule || spec.check)} no longer reports a problem
        {spec.target && (
          <>
            {" "}
            at <Code>{spec.target}</Code>
          </>
        )}
      </p>
    </div>
  );
}
