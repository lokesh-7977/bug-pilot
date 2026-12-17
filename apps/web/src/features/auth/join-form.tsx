import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "@tanstack/react-router";
import { useServerFn } from "@tanstack/react-start";
import { type FormEvent, useState } from "react";
import type { Schemas } from "~/shared/api/client";
import { ROLES } from "~/shared/ui/access";
import { Button } from "~/shared/ui/button";
import { CopyButton } from "~/shared/ui/copy-button";
import { Field, Input } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import { join } from "./session.functions";

/** `name` is the signed-in person, or null when the visitor has no account yet. */
export function JoinForm({ name }: { name: string | null }) {
  const router = useRouter();
  const client = useQueryClient();
  const send = useServerFn(join);
  const [problem, setProblem] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [joined, setJoined] = useState<Schemas["Joined"] | null>(null);

  const open = async () => {
    client.clear();
    await router.navigate({ to: "/projects" });
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const entered = String(new FormData(event.currentTarget).get("name") ?? "");
    setPending(true);
    const result = await send({
      data: {
        code: window.location.hash.slice(1),
        name: entered.trim(),
        signedIn: name !== null,
      },
    }).catch(() => ({
      problem: "This link is incomplete. Open it again, or ask for a new one.",
      joined: null,
    }));
    setPending(false);
    setProblem(result.problem);
    if (!result.joined) return;
    if (result.joined.token) setJoined(result.joined);
    else await open();
  };

  if (joined)
    return (
      <div className="grid gap-4">
        <p>
          You are {ROLES[joined.role].name} in {joined.workspace_name}. This is
          your access token. You need it to sign in again, so save it in your
          password manager now. It cannot be shown again.
        </p>
        <code className="select-all rounded-md bg-tint p-3 font-mono text-sm [overflow-wrap:anywhere]">
          {joined.token}
        </code>
        <div className="flex flex-wrap gap-2">
          <CopyButton value={joined.token ?? ""} label="Copy token" />
          <Button tone="solid" onClick={open}>
            I saved it, continue
          </Button>
        </div>
      </div>
    );
  return (
    <form onSubmit={submit} method="post" className="grid gap-4">
      {name === null && (
        <Field label="Your name" hint="Other members see this name.">
          {(control) => (
            <Input
              {...control}
              name="name"
              required
              maxLength={100}
              autoComplete="name"
              className="h-11"
            />
          )}
        </Field>
      )}
      {problem && <Notice tone="error">{problem}</Notice>}
      <Button type="submit" tone="solid" size="lg" pending={pending}>
        {name === null ? "Join" : `Join as ${name}`}
      </Button>
    </form>
  );
}
