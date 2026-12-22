import { createFileRoute, Link } from "@tanstack/react-router";
import { useServerFn } from "@tanstack/react-start";
import { AccountForm } from "~/features/auth/account-form";
import { AuthPage } from "~/features/auth/auth-page";
import { meQuery } from "~/features/auth/queries";
import { join } from "~/features/auth/session.functions";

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
  const send = useServerFn(join);
  return (
    <AuthPage
      title="Join a workspace"
      intro="Someone invited you to test web apps together with BugPilot."
      footer={
        name === null && (
          <>
            Already have an account?{" "}
            <Link to="/sign-in" className="underline underline-offset-4">
              Sign in
            </Link>{" "}
            first, then open the link again.
          </>
        )
      }
    >
      <AccountForm
        asks={name === null ? ["name", "email", "password"] : []}
        isNew
        action={name === null ? "Join" : `Join as ${name}`}
        next="/projects"
        send={(entry) =>
          send({
            data: {
              ...entry,
              code: window.location.hash.slice(1),
              signedIn: name !== null,
            },
          })
        }
      />
    </AuthPage>
  );
}
