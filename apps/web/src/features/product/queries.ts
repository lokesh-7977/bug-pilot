import { queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type Fact = Schemas["FactView"];
export type FactDetail = Schemas["FactDetail"];
export type Product = Schemas["ProductView"];
export type FactKind = Fact["kind"];
export type NewKind = Schemas["FactInput"]["kind"];

export const productQuery = (project_id: string, hidden = false) =>
  queryOptions({
    queryKey: ["projects", project_id, "product", { hidden }],
    queryFn: () =>
      unwrap(
        api.GET("/projects/{project_id}/product", {
          params: { path: { project_id }, query: { hidden } },
        }),
      ),
  });

export const factQuery = (project_id: string, fact_id: string) =>
  queryOptions({
    queryKey: ["projects", project_id, "product", "fact", fact_id],
    queryFn: () =>
      unwrap(
        api.GET("/projects/{project_id}/product/{fact_id}", {
          params: { path: { project_id, fact_id } },
        }),
      ),
  });

export const exportUrl = (projectId: string) =>
  `/api/projects/${projectId}/product/export`;

/** In the order in which a person gets to know a product. What needs a decision comes first. */
export const KINDS: Record<
  Exclude<FactKind, "purpose">,
  { label: string; about: string }
> = {
  conflict: {
    label: "Contradictions",
    about: "Two sources say different things. BugPilot does not choose one.",
  },
  gap: {
    label: "Open questions",
    about: "What nobody told BugPilot and nothing showed.",
  },
  feature: {
    label: "Features",
    about: "Parts of the app, from its pages, its API and the requirements.",
  },
  entity: {
    label: "Data",
    about: "Things the app keeps records of, read from its forms.",
  },
  rule: {
    label: "Rules",
    about:
      "Requirements, and limits that the app showed. What the app does is not always what it should do.",
  },
  role: {
    label: "Roles",
    about: "Kinds of users, from logins, requirements and runs.",
  },
  persona: {
    label: "Personas",
    about: "People the product is for, from user stories.",
  },
  workflow: {
    label: "Workflows",
    about: "What runs can test from start to end.",
  },
  integration: {
    label: "Connections",
    about: "APIs and other sites the app works with.",
  },
};

export const STATUSES: Record<Fact["status"], { label: string; icon: string }> =
  {
    approved: { label: "Confirmed by a person", icon: "passed" },
    observed: { label: "Seen in the app", icon: "seen" },
    inferred: { label: "Read, not confirmed", icon: "planned" },
    disputed: { label: "Disputed", icon: "reopened" },
    stale: { label: "Not true any more", icon: "stale" },
    unknown: { label: "Open", icon: "inconclusive" },
  };

export const SOURCES: Record<Fact["sources"][number]["type"], string> = {
  requirement: "Requirement",
  document: "Document",
  code: "Source code",
  specification: "API specification",
  observed: "Running app",
  setting: "Project settings",
  person: "Typed in by",
};

type Limits = {
  min_length?: number;
  max_length?: number;
  min_value?: string;
  max_value?: string;
  required?: boolean;
};

/** The limits of one field, as a person would say them. */
export function spoken(limits: Limits) {
  const said = [
    limits.required === true && "required",
    limits.required === false && "optional",
    limits.min_length !== undefined &&
      `at least ${limits.min_length} characters`,
    limits.max_length !== undefined &&
      `at most ${limits.max_length} characters`,
    limits.min_value !== undefined && `not below ${limits.min_value}`,
    limits.max_value !== undefined && `not above ${limits.max_value}`,
  ];
  return said.filter(Boolean).join(", ");
}

export type EntityField = Limits & { name: string; kind: string };

/** What no source says any more is history, unless somebody asks for it. */
export const current = (facts: Fact[]) =>
  facts.filter((item) => item.status !== "stale");
