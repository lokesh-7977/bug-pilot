import { createFileRoute, redirect } from "@tanstack/react-router";
import { useServerFn } from "@tanstack/react-start";
import { z } from "zod";
import { AccountForm } from "~/features/auth/account-form";
import { AuthPage } from "~/features/auth/auth-page";
import { meQuery } from "~/features/auth/queries";
import { needsSetup, signIn } from "~/features/auth/session.functions";

/** Only a path on this site: never let a link send someone elsewhere after signing in. */
const LocalPath = z
  .string()
  .regex(/^\/(?![/\\])/)
  .optional()
  .catch(undefined);

export const Route = createFileRoute("/sign-in")({
  validateSearch: z.object({ next: LocalPath }),
  beforeLoad: async ({ context, search }) => {
    const me = await context.queryClient
      .fetchQuery({ ...meQuery, retry: false })
      .catch(() => null);
    if (me) throw redirect({ href: search.next ?? "/overview" });
    if (await needsSetup()) throw redirect({ to: "/setup" });
  },
  head: () => ({ meta: [{ title: "Sign in | BugPilot" }] }),
  component: SignIn,
});

function SignIn() {
  const { next } = Route.useSearch();
  const send = useServerFn(signIn);
  return (
    <AuthPage
      title="Sign in"
      intro="Use your email address and password."
      footer="Forgot your password? Ask the person who runs BugPilot for a new link."
    >
      <AccountForm
        asks={["email", "password"]}
        isNew={false}
        action="Sign in"
        next={next ?? "/overview"}
        send={({ email, password }) => send({ data: { email, password } })}
      />
    </AuthPage>
  );
}
