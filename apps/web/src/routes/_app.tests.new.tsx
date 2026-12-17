import {
  useMutation,
  useQueryClient,
  useSuspenseQuery,
} from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { projectQuery } from "~/features/projects/queries";
import { refreshTests } from "~/features/tests/queries";
import { TestForm, type TestValues } from "~/features/tests/test-form";
import { api, unwrap } from "~/shared/api/client";
import { Page, PageHeader } from "~/shared/ui/layout";
import { toast } from "~/shared/ui/toast";

export const Route = createFileRoute("/_app/tests/new")({
  validateSearch: z.object({ project: z.string() }),
  loaderDeps: ({ search }) => search,
  loader: ({ context, deps }) =>
    context.queryClient.ensureQueryData(projectQuery(deps.project)),
  head: () => ({ meta: [{ title: "New test | BugPilot" }] }),
  component: NewTest,
});

function NewTest() {
  const { project: projectId } = Route.useSearch();
  const { data: project } = useSuspenseQuery(projectQuery(projectId));
  const client = useQueryClient();
  const navigate = Route.useNavigate();
  const create = useMutation({
    mutationFn: (values: TestValues) =>
      unwrap(
        api.POST("/projects/{project_id}/tests", {
          params: { path: { project_id: projectId } },
          body: {
            ...values,
            description: "",
            tags: [],
            requirements: [],
            status: "approved",
            status_reason: "",
          },
        }),
      ),
    onSuccess: async (test) => {
      toast("Test saved");
      await refreshTests(client, projectId);
      await navigate({ to: "/tests/$testId", params: { testId: test.id } });
    },
  });
  return (
    <Page className="max-w-3xl">
      <PageHeader title="New test" description={project.name} />
      <TestForm
        projectId={projectId}
        pending={create.isPending}
        error={create.error?.message}
        onSave={(values) => create.mutate(values)}
        onCancel={() =>
          navigate({
            to: "/projects/$projectId",
            params: { projectId },
            search: { tab: "tests" },
          })
        }
      />
    </Page>
  );
}
