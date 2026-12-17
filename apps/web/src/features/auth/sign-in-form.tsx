import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "@tanstack/react-router";
import { useServerFn } from "@tanstack/react-start";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "~/shared/ui/button";
import { Field, Input } from "~/shared/ui/field";
import { signIn } from "./session.functions";

const Form = z.object({
  token: z.string().trim().min(1, "Enter your access token"),
});

export function SignInForm({ next }: { next: string }) {
  const router = useRouter();
  const client = useQueryClient();
  const send = useServerFn(signIn);
  const { register, handleSubmit, setError, formState } = useForm({
    resolver: zodResolver(Form),
    defaultValues: { token: "" },
  });

  const submit = handleSubmit(async (data) => {
    const result = await send({ data }).catch(() => ({
      problem: "That token was not accepted. Check that you copied all of it.",
    }));
    if (result.problem) return setError("token", { message: result.problem });
    // Nothing cached for a previous person may survive a sign-in.
    client.clear();
    await router.navigate({ href: next });
  });

  return (
    // POST: without JavaScript the token must never end up in the address bar.
    <form onSubmit={submit} method="post" className="grid gap-4" noValidate>
      <Field label="Access token" error={formState.errors.token?.message}>
        {(control) => (
          <Input
            {...control}
            {...register("token")}
            type="password"
            autoComplete="current-password"
            spellCheck={false}
            className="h-11 font-mono"
          />
        )}
      </Field>
      <Button
        type="submit"
        tone="solid"
        size="lg"
        pending={formState.isSubmitting}
      >
        Sign in
      </Button>
    </form>
  );
}
