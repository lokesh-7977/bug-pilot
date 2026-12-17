import { createFileRoute } from "@tanstack/react-router";
import { AllSuites, allSuitesQuery } from "~/features/tests/all-suites";
import { Page, PageHeader } from "~/shared/ui/layout";

export const Route = createFileRoute("/_app/suites")({
  loader: ({ context }) => context.queryClient.ensureQueryData(allSuitesQuery),
  head: () => ({ meta: [{ title: "Test suites | BugPilot" }] }),
  component: () => (
    <Page>
      <PageHeader
        title="Test suites"
        description="Saved tests that run together, from every project you can open."
      />
      <AllSuites />
    </Page>
  ),
});
