import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "@tanstack/react-router";
import { Eye, EyeOff } from "lucide-react";
import { type ComponentProps, type FormEvent, useState } from "react";
import { Button } from "~/shared/ui/button";
import { Field, Input } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";

export const SHORTEST_PASSWORD = 10;

/** With a button that shows the password, so that nobody needs to type it twice. */
export function PasswordInput({ className, ...rest }: ComponentProps<"input">) {
  const [shown, setShown] = useState(false);
  const Icon = shown ? EyeOff : Eye;
  return (
    <span className="relative block">
      <Input
        type={shown ? "text" : "password"}
        spellCheck={false}
        autoCapitalize="none"
        maxLength={200}
        required
        className={`pr-11 ${className ?? ""}`}
        {...rest}
      />
      <button
        type="button"
        aria-label={shown ? "Hide password" : "Show password"}
        aria-pressed={shown}
        onClick={() => setShown(!shown)}
        className="absolute inset-y-0 right-0 grid w-10 place-items-center text-ink-3 hover:text-ink"
      >
        <Icon className="size-4" aria-hidden />
      </button>
    </span>
  );
}

export type Entry = { name: string; email: string; password: string };

/** Name, email address and password: whichever of them this page asks for. */
export function AccountForm({
  asks,
  isNew,
  action,
  next,
  send,
}: {
  asks: (keyof Entry)[];
  /** A password that is chosen here, not one that exists already. */
  isNew: boolean;
  action: string;
  next: string;
  send: (entry: Entry) => Promise<{ problem: string | null }>;
}) {
  const router = useRouter();
  const client = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const read = (name: keyof Entry) => String(values.get(name) ?? "");
    setPending(true);
    const result = await send({
      name: read("name").trim(),
      email: read("email").trim(),
      password: read("password"),
    }).catch(() => ({
      problem: "That did not work. Check what you entered, then try again.",
    }));
    setProblem(result.problem);
    if (result.problem) return setPending(false);
    // Nothing cached for a previous person may survive a sign-in.
    client.clear();
    await router.navigate({ href: next });
  };

  return (
    // POST: without JavaScript the password must never end up in the address bar.
    <form onSubmit={submit} method="post" className="grid gap-4">
      {asks.includes("name") && (
        <Field label="Your name" hint="Other people see this name.">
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
      {asks.includes("email") && (
        <Field label="Email address">
          {(control) => (
            <Input
              {...control}
              name="email"
              type="email"
              required
              maxLength={254}
              autoComplete="username"
              className="h-11"
            />
          )}
        </Field>
      )}
      {asks.includes("password") && (
        <Field
          label={isNew ? "Choose a password" : "Password"}
          hint={isNew ? `At least ${SHORTEST_PASSWORD} characters.` : undefined}
        >
          {(control) => (
            <PasswordInput
              {...control}
              name="password"
              minLength={isNew ? SHORTEST_PASSWORD : undefined}
              autoComplete={isNew ? "new-password" : "current-password"}
              className="h-11"
            />
          )}
        </Field>
      )}
      {problem && <Notice tone="error">{problem}</Notice>}
      <Button type="submit" tone="solid" size="lg" pending={pending}>
        {action}
      </Button>
    </form>
  );
}
