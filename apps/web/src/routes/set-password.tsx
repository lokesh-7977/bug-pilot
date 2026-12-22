import { createFileRoute } from "@tanstack/react-router";
import { useServerFn } from "@tanstack/react-start";
import { AccountForm } from "~/features/auth/account-form";
import { AuthPage } from "~/features/auth/auth-page";
import { choosePassword } from "~/features/auth/session.functions";

export const Route = createFileRoute("/set-password")({
  head: () => ({ meta: [{ title: "Choose a password | BugPilot" }] }),
  component: SetPassword,
});

function SetPassword() {
  const send = useServerFn(choosePassword);
  return (
    <AuthPage
      title="Choose a password"
      intro="This link works once. Other places where you are signed in are signed out."
    >
      <AccountForm
        asks={["password"]}
        isNew
        action="Save and sign in"
        next="/overview"
        // Behind the #, so that the code never reaches a server log.
        send={({ password }) =>
          send({ data: { code: window.location.hash.slice(1), password } })
        }
      />
    </AuthPage>
  );
}
