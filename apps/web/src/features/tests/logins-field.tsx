import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { savedLoginsQuery } from "~/features/projects/queries";
import { loginName } from "~/features/projects/saved-logins-panel";
import type { Schemas } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Field, Input, Select } from "~/shared/ui/field";
import { testsQuery } from "./queries";

type Login = Schemas["Login"];
export type LoginDraft = Login & { id: number };

const KINDS: Record<Login["kind"], string> = {
  header: "Token or API key",
  basic: "User name and password (HTTP)",
  session: "Saved browser login",
  test: "A saved test that signs in",
};
let next = 0;

/** Only what the chosen kind uses, so that nothing left over from another kind is stored. */
export const toLogins = (items: LoginDraft[]): Login[] =>
  items.map(
    ({ name, kind, header, prefix, secret, username, session, case_id }) => ({
      name: name.trim(),
      kind,
      header: (kind === "header" && header?.trim()) || "Authorization",
      prefix: kind === "header" ? (prefix ?? "") : "",
      secret: kind === "header" || kind === "basic" ? (secret ?? "") : "",
      username: kind === "basic" ? (username ?? "").trim() : "",
      session: kind === "session" ? (session ?? "") : "",
      case_id: kind === "test" ? (case_id ?? "") : "",
    }),
  );

/** Different kinds of users, so that tests can check who may do what. */
export function LoginsField({
  projectId,
  secrets,
  items,
  onChange,
}: {
  projectId: string;
  /** Names of the secrets entered above. */
  secrets: string[];
  items: LoginDraft[];
  onChange: (items: LoginDraft[]) => void;
}) {
  const { data: sessions = [] } = useQuery(savedLoginsQuery(projectId));
  const { data: tests = [] } = useQuery(testsQuery(projectId));
  const set = (id: number, change: Partial<Login>) =>
    onChange(
      items.map((item) => (item.id === id ? { ...item, ...change } : item)),
    );
  const secretField = (item: LoginDraft, label: string) => (
    <Field
      label={label}
      hint={secrets.length ? undefined : "Add it under Secrets first."}
    >
      {(control) => (
        <Select
          {...control}
          required
          value={item.secret ?? ""}
          onChange={(event) => set(item.id, { secret: event.target.value })}
        >
          <option value="">Choose a secret</option>
          {secrets.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </Select>
      )}
    </Field>
  );
  return (
    <fieldset className="grid gap-3">
      <legend className="font-medium">Logins</legend>
      <p className="text-sm text-ink-3">
        Name each kind of user, such as admin and customer. Tests choose one by
        name.
      </p>
      {items.map((item) => (
        <div
          key={item.id}
          className="grid gap-3 rounded-md border border-line-strong p-3"
        >
          <div className="flex items-end gap-2">
            <Field label="Name" className="flex-1">
              {(control) => (
                <Input
                  {...control}
                  required
                  pattern="[A-Za-z0-9][A-Za-z0-9 _\-]{0,39}"
                  title="Letters, digits, spaces, - and _"
                  placeholder="admin"
                  value={item.name}
                  onChange={(event) =>
                    set(item.id, { name: event.target.value })
                  }
                />
              )}
            </Field>
            <Field label="How" className="flex-1">
              {(control) => (
                <Select
                  {...control}
                  value={item.kind}
                  onChange={(event) =>
                    set(item.id, { kind: event.target.value as Login["kind"] })
                  }
                >
                  {Object.entries(KINDS).map(([kind, label]) => (
                    <option key={kind} value={kind}>
                      {label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Button
              tone="ghost"
              size="icon"
              aria-label={`Remove login ${item.name}`}
              onClick={() => onChange(items.filter((i) => i.id !== item.id))}
            >
              <X aria-hidden />
            </Button>
          </div>
          {item.kind === "header" && (
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Header">
                {(control) => (
                  <Input
                    {...control}
                    required
                    className="font-mono"
                    value={item.header ?? "Authorization"}
                    onChange={(event) =>
                      set(item.id, { header: event.target.value })
                    }
                  />
                )}
              </Field>
              <Field label="Text before it">
                {(control) => (
                  <Input
                    {...control}
                    className="font-mono"
                    maxLength={40}
                    placeholder="Bearer "
                    value={item.prefix ?? ""}
                    onChange={(event) =>
                      set(item.id, { prefix: event.target.value })
                    }
                  />
                )}
              </Field>
              {secretField(item, "Value")}
            </div>
          )}
          {item.kind === "basic" && (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="User name">
                {(control) => (
                  <Input
                    {...control}
                    required
                    maxLength={200}
                    autoComplete="off"
                    value={item.username ?? ""}
                    onChange={(event) =>
                      set(item.id, { username: event.target.value })
                    }
                  />
                )}
              </Field>
              {secretField(item, "Password")}
            </div>
          )}
          {item.kind === "session" && (
            <Field
              label="Saved login"
              hint={
                sessions.length
                  ? undefined
                  : "Upload one in the project's settings first."
              }
            >
              {(control) => (
                <Select
                  {...control}
                  required
                  value={item.session ?? ""}
                  onChange={(event) =>
                    set(item.id, { session: event.target.value })
                  }
                >
                  <option value="">Choose a saved login</option>
                  {sessions.map(({ credential_reference: reference }) => (
                    <option key={reference} value={reference}>
                      {loginName(reference)}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
          {item.kind === "test" && (
            <Field
              label="Test that signs in"
              hint="It runs once, and the tests start with the login it leaves in the browser."
            >
              {(control) => (
                <Select
                  {...control}
                  required
                  value={item.case_id ?? ""}
                  onChange={(event) =>
                    set(item.id, { case_id: event.target.value })
                  }
                >
                  <option value="">Choose a browser test</option>
                  {tests
                    .filter(
                      (test) =>
                        test.kind === "browser" && test.status === "approved",
                    )
                    .map((test) => (
                      <option key={test.id} value={test.id}>
                        {test.title}
                      </option>
                    ))}
                </Select>
              )}
            </Field>
          )}
        </div>
      ))}
      <Button
        size="sm"
        className="justify-self-start"
        onClick={() =>
          onChange([
            ...items,
            {
              // Below zero, so that it never meets an id from the environment form.
              id: --next,
              name: "",
              kind: "header",
              header: "Authorization",
              prefix: "Bearer ",
              secret: "",
              username: "",
              session: "",
              case_id: "",
            },
          ])
        }
      >
        <Plus aria-hidden />
        Add login
      </Button>
    </fieldset>
  );
}
