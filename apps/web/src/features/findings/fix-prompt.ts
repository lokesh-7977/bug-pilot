import { queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type FixPrompt = Schemas["FixPromptView"];
export type FixMode = FixPrompt["mode"];

export const FIX_MODES: Record<FixMode, { label: string; about: string }> = {
  concise: { label: "Concise", about: "Only what is needed to start." },
  detailed: {
    label: "Detailed",
    about: "With values, evidence and confirmed facts.",
  },
  investigation: {
    label: "Investigation only",
    about: "Asks for an explanation. No code is changed.",
  },
};

/** Section titles stand alone on a line that ends with a colon. */
const TITLE = /^([A-Z][^\n:]*):$/;

/** The prompt as Markdown. Works for edited text too, whatever was changed in it. */
export function toMarkdown(text: string) {
  return text
    .split("\n")
    .map((line, index, lines) => {
      const before = index === 0 || lines[index - 1]?.trim() === "";
      const group = /^=== (.+) ===$/.exec(line);
      if (group) return `## ${group[1]}\n`;
      const title = before && TITLE.exec(line);
      return title ? `### ${title[1]}\n` : line;
    })
    .join("\n");
}

export const fixVersionsQuery = (findingIds: string[]) =>
  queryOptions({
    queryKey: ["fix-prompts", [...findingIds].sort()],
    queryFn: () =>
      unwrap(
        api.GET("/fix-prompts", {
          params: { query: { finding_id: findingIds } },
        }),
      ),
  });

export const draftFixPrompt = (findingIds: string[], mode: FixMode) =>
  unwrap(
    api.GET("/fix-prompts/draft", {
      params: { query: { finding_id: findingIds, mode } },
    }),
  );

export const saveFixPrompt = (
  findingIds: string[],
  mode: FixMode,
  text?: string,
) =>
  unwrap(
    api.POST("/fix-prompts", {
      body: { finding_ids: findingIds, mode, text: text ?? null },
    }),
  );

export const relatedQuery = (findingId: string) =>
  queryOptions({
    queryKey: ["findings", findingId, "related"],
    queryFn: () =>
      unwrap(
        api.GET("/findings/{finding_id}/related", {
          params: { path: { finding_id: findingId } },
        }),
      ),
  });
