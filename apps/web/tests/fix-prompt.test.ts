import { afterEach, describe, expect, it, vi } from "vitest";
import { toMarkdown } from "~/features/findings/fix-prompt";
import { copyText } from "~/shared/lib/clipboard";

describe("the prompt as Markdown", () => {
  it("turns section titles into headings and leaves the rest alone", () => {
    const text = [
      "Act as a senior engineer.",
      "",
      "=== Finding 1 of 2 ===",
      "",
      "Confirmed facts:",
      "- Error message: Name is required:",
      "1. Type “a:” into “Name”",
    ].join("\n");
    expect(toMarkdown(text)).toBe(
      [
        "Act as a senior engineer.",
        "",
        "## Finding 1 of 2\n",
        "",
        "### Confirmed facts\n",
        "- Error message: Name is required:",
        "1. Type “a:” into “Name”",
      ].join("\n"),
    );
  });

  it("keeps what a person wrote", () => {
    expect(toMarkdown("Only change the server")).toBe("Only change the server");
  });
});

describe("copying", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("copies exactly the given text", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    expect(await copyText("edited text")).toBe(true);
    expect(writeText).toHaveBeenCalledWith("edited text");
  });

  it("says so when the browser refuses, or has no clipboard", async () => {
    vi.stubGlobal("navigator", {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error("no")) },
    });
    expect(await copyText("a")).toBe(false);
    vi.stubGlobal("navigator", {});
    expect(await copyText("a")).toBe(false);
  });
});
