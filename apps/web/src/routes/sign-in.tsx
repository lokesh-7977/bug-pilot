import { createFileRoute, Link, redirect } from "@tanstack/react-router";
import { z } from "zod";
import { meQuery } from "~/features/auth/queries";
import { SignInForm } from "~/features/auth/sign-in-form";
import { Brand } from "~/shared/ui/brand";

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
  },
  head: () => ({ meta: [{ title: "Sign in | BugPilot" }] }),
  component: SignIn,
});

function SignIn() {
  const { next } = Route.useSearch();
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <main className="grid content-between gap-10 p-6 sm:p-10">
        <Link to="/" className="w-fit">
          <Brand />
        </Link>
        <div className="mx-auto grid w-full max-w-sm gap-6">
          <div className="grid gap-2">
            <h1 className="display text-4xl leading-tight">Sign in</h1>
            <p className="text-ink-2">
              Use the access token you were given. If you run BugPilot yourself,
              it is the
              <code className="mx-1 font-mono text-sm">API_TOKEN</code>in your
              <code className="ml-1 font-mono text-sm">.env</code> file.
            </p>
          </div>
          <SignInForm next={next ?? "/overview"} />
        </div>
        <p className="text-sm text-ink-3">
          Your token is kept in an encrypted cookie for 12 hours. Scripts on
          this page cannot read it.
        </p>
      </main>
      <img
        src="/meadow.webp"
        alt=""
        className="hidden h-dvh w-full object-cover lg:sticky lg:top-0 lg:block dark:brightness-75"
      />
    </div>
  );
}
