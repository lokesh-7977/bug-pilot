import { createFileRoute, Outlet, redirect } from "@tanstack/react-router";
import { meQuery } from "~/features/auth/queries";
import { Shell } from "~/features/shell/shell";
import { isSignedOut } from "~/shared/api/client";
import { StandaloneError } from "~/shared/ui/page-states";

/** Everything below needs a signed-in person. The API checks every request again by itself. */
export const Route = createFileRoute("/_app")({
  beforeLoad: async ({ context, location }) => {
    try {
      await context.queryClient.ensureQueryData({ ...meQuery, retry: false });
    } catch (error) {
      if (isSignedOut(error))
        throw redirect({ to: "/sign-in", search: { next: location.href } });
      throw error;
    }
  },
  errorComponent: StandaloneError,
  component: () => (
    <Shell>
      <Outlet />
    </Shell>
  ),
});
