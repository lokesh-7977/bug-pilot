import { createFileRoute, redirect } from "@tanstack/react-router";
import { useServerFn } from "@tanstack/react-start";
import { AccountForm } from "~/features/auth/account-form";
import { AuthPage } from "~/features/auth/auth-page";
import { needsSetup, setUp } from "~/features/auth/session.functions";

export const Route = createFileRoute("/setup")({
  beforeLoad: async () => {
    if (!(await needsSetup())) throw redirect({ to: "/sign-in" });
  },
  head: () => ({ meta: [{ title: "Set up | BugPilot" }] }),
  component: SetUp,
});

function SetUp() {
  const send = useServerFn(setUp);
  return (
    <AuthPage
      title="Create your account"
      intro="You run this BugPilot. Your account can open every project, add people and connect services."
      footer="The password is stored as a hash that cannot be turned back into it."
    >
      <AccountForm
        asks={["name", "email", "password"]}
        isNew
        action="Create account"
        next="/overview"
        send={(entry) => send({ data: entry })}
      />
    </AuthPage>
  );
}
