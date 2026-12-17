import { createFileRoute, Link } from "@tanstack/react-router";
import { JoinForm } from "~/features/auth/join-form";
import { meQuery } from "~/features/auth/queries";
import { Brand } from "~/shared/ui/brand";

export const Route = createFileRoute("/join")({
  loader: async ({ context }) => {
    const me = await context.queryClient
      .fetchQuery({ ...meQuery, retry: false })
      .catch(() => null);
    return { name: me?.name ?? null };
  },
  head: () => ({ meta: [{ title: "Join a workspace | BugPilot" }] }),
  component: Join,
});

function Join() {
  const { name } = Route.useLoaderData();
  return (
    <main className="mx-auto grid min-h-dvh w-full max-w-md content-center gap-8 p-6">
      <Link to="/" className="w-fit">
        <Brand />
      </Link>
      <div className="grid gap-2">
        <h1 className="display text-4xl leading-tight">Join a workspace</h1>
        <p className="text-ink-2">
          Someone invited you to test web apps together with BugPilot.
        </p>
      </div>
      <JoinForm name={name} />
      {name === null && (
        <p className="text-sm text-ink-2">
          Already have an account?{" "}
          <Link to="/sign-in" className="underline underline-offset-4">
            Sign in
          </Link>{" "}
          first, then open the link again.
        </p>
      )}
    </main>
  );
}
