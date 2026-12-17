import { createFileRoute } from "@tanstack/react-router";
import { Integrations } from "~/features/integrations/integrations-page";
import { capabilitiesQuery } from "~/features/settings/queries";
import { Page, PageHeader } from "~/shared/ui/layout";

export const Route = createFileRoute("/_app/integrations")({
  loader: ({ context }) =>
    context.queryClient.ensureQueryData(capabilitiesQuery),
  head: () => ({ meta: [{ title: "Integrations | BugPilot" }] }),
  component: () => (
    <Page>
      <PageHeader
        title="Integrations"
        description="Connect BugPilot to the tools you already use. All of them are optional."
      />
      <Integrations />
    </Page>
  ),
});
