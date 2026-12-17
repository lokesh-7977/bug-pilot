import type { Schemas } from "~/shared/api/client";

type Check = Schemas["RunSummary"]["audits"][number];

/** The page checks, named the same way in the form, the report and on the home page. */
export const CHECKS: Record<Check, { label: string; hint: string }> = {
  runtime: {
    label: "Errors",
    hint: "Console errors, failed requests and broken pages",
  },
  links: { label: "Links", hint: "Links on the page that lead nowhere" },
  accessibility: {
    label: "Accessibility",
    hint: "Automated checks with axe-core",
  },
  responsive: {
    label: "Small screens",
    hint: "Content that overflows or is cut off on a phone",
  },
  controls: { label: "Controls", hint: "Buttons that do nothing when clicked" },
  inputs: {
    label: "Fields and buttons",
    hint: "Using one causes an error or an empty page",
  },
  performance: {
    label: "Speed",
    hint: "Pages that load slowly, jump around or are very large",
  },
};

/** The checks to choose from. Using every field belongs to the full website test. */
export const CHECK_KEYS = Object.keys(CHECKS).filter(
  (key) => key !== "inputs",
) as [Check, ...Check[]];
