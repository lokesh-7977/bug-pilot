import { type QueryClient, queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type TestCase = Schemas["CaseView"];
// The generated types mark fields with a default as optional, but the API always sends them.
export type BrowserStep = Required<Schemas["BrowserStep"]>;
export type BrowserSpec = Required<Omit<Schemas["BrowserSpec"], "steps">> & {
  steps: BrowserStep[];
};
export type ApiRequest = Required<Schemas["ApiRequest"]>;
export type ApiSpec = Required<Omit<Schemas["ApiSpec"], "requests">> & {
  requests: ApiRequest[];
};
export type TestSpec =
  | BrowserSpec
  | ApiSpec
  | Required<Schemas["FormSpec"]>
  | Required<Schemas["PageSpec"]>;
export type TestDetail = Omit<Schemas["CaseDetail"], "spec"> & {
  spec: TestSpec;
};
export type TestVersion = Omit<Schemas["CaseVersionView"], "spec"> & {
  spec: TestSpec;
};
export type Assertion = Schemas["Assertion"];
export type Target = Schemas["Target"];
export type Execution = Schemas["ExecutionView"];
export type Suite = Schemas["SuiteView"];
export type Environment = Schemas["EnvironmentView"];
export type Contract = Schemas["ContractView"];
export type Healing = Schemas["HealingView"];

const project = (project_id: string) => ({ params: { path: { project_id } } });
const test = (case_id: string) => ({ params: { path: { case_id } } });

export const testsQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "tests"],
    queryFn: () => unwrap(api.GET("/projects/{project_id}/tests", project(id))),
  });

export const suitesQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "suites"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/suites", project(id))),
  });

export const environmentsQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "environments"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/environments", project(id))),
  });

export const contractsQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "contracts"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/contracts", project(id))),
  });

export const healingQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "healing"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/healing", project(id))),
  });

export const testQuery = (id: string) =>
  queryOptions({
    queryKey: ["tests", id],
    queryFn: async () =>
      (await unwrap(api.GET("/tests/{case_id}", test(id)))) as TestDetail,
  });

export const testVersionsQuery = (id: string) =>
  queryOptions({
    queryKey: ["tests", id, "versions"],
    queryFn: async () =>
      (await unwrap(
        api.GET("/tests/{case_id}/versions", test(id)),
      )) as TestVersion[],
  });

export const testResultsQuery = (id: string) =>
  queryOptions({
    queryKey: ["tests", id, "results"],
    queryFn: () => unwrap(api.GET("/tests/{case_id}/results", test(id))),
  });

export const runResultsQuery = (runId: string, moving: boolean) =>
  queryOptions({
    queryKey: ["runs", runId, "tests"],
    queryFn: () =>
      unwrap(
        api.GET("/runs/{run_id}/tests", {
          params: { path: { run_id: runId } },
        }),
      ),
    refetchInterval: moving ? 2000 : false,
  });

/** Lists, counts and latest results all depend on the saved tests. */
export const refreshTests = (client: QueryClient, projectId: string) =>
  Promise.all([
    client.invalidateQueries({ queryKey: ["projects", projectId] }),
    client.invalidateQueries({ queryKey: ["tests"] }),
  ]);

export const KINDS: Record<TestCase["kind"], string> = {
  browser: "Browser steps",
  api: "API requests",
  form: "Wrong value in a form",
  page: "Page check",
};

export const RISKS: Record<TestCase["risk"], string> = {
  read_only: "Changes nothing",
  low: "Fills in fields",
  state_changing: "Changes data",
  destructive: "May delete or pay",
};
