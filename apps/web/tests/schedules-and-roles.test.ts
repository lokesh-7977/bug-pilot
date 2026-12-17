import { describe, expect, it } from "vitest";
import { readCron, writeCron } from "~/features/automation/queries";
import { formatDuration, formatUsd, parseDate } from "~/shared/lib/format";
import { can } from "~/shared/ui/access";

describe("schedules", () => {
  it.each([
    ["0 6 * * *", "Every day at 06:00"],
    ["30 9 * * 1-5", "Monday to Friday at 09:30"],
    ["0 8 * * 1", "Every Monday at 08:00"],
    ["0 */4 * * *", "Every 4 hours"],
    ["0 6 1 * *", "Cron 0 6 1 * *"],
  ])("says %s in words and writes it back", (cron, words) => {
    const read = readCron(cron);
    expect(read.words).toBe(words);
    expect(writeCron({ ...read, cron })).toBe(cron);
  });
});

describe("roles", () => {
  it("lets viewers look and nothing else", () => {
    for (const action of ["run", "write", "approve", "configure"] as const)
      expect(can("viewer", action)).toBe(false);
    expect(can("owner", "manage")).toBe(true);
  });

  it("does not let developers approve tests", () => {
    expect(can("developer", "write")).toBe(true);
    expect(can("developer", "approve")).toBe(false);
  });
});

describe("format", () => {
  it("reads times without an offset as UTC", () =>
    expect(parseDate("2026-12-17T10:00:00").toISOString()).toBe(
      "2026-12-17T10:00:00.000Z",
    ));
  it("does not round small costs to nothing", () =>
    expect(formatUsd(0.0004)).toBe("$0.0004"));
  it("writes durations", () => expect(formatDuration(125)).toBe("2m 5s"));
});
