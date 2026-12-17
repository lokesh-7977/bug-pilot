import { describe, expect, it } from "vitest";
import { explainError } from "~/features/runs/explain-error";
import { doingNow, waitingMoves } from "~/features/runs/live-pointer";
import { MODE_KEYS, MODES } from "~/features/runs/modes";
import { isLive, outcomeOf, type RunSummary } from "~/features/runs/queries";
import { readAddress } from "~/features/runs/quick-scan-form";
import {
  handOfKey,
  pointIn,
  signInGap,
  signInOf,
} from "~/features/runs/sign-in";
import { statusLook } from "~/shared/ui/status";

describe("address of a quick scan", () => {
  it.each([
    ["example.com", "https://example.com/"],
    [" https://example.com/shop ", "https://example.com/shop"],
    ["http://example.com", "http://example.com/"],
    ["localhost:5173", "http://localhost:5173/"],
    ["127.0.0.1:8080/app", "http://127.0.0.1:8080/app"],
    ["192.168.1.4", "http://192.168.1.4/"],
  ])("reads %s", (text, url) => expect(readAddress(text)).toBe(url));

  it.each(["", "   ", "my shop", "https://"])("refuses “%s”", (text) =>
    expect(() => readAddress(text)).toThrow("Enter an address"),
  );
});

describe("run outcome", () => {
  const run = (status: string, failed = 0) =>
    ({ kind: "tests", status, tests: { failed } }) as unknown as RunSummary;

  it("does not call a run with failed tests completed", () => {
    expect(outcomeOf(run("completed", 1))).not.toBe("completed");
    expect(statusLook(outcomeOf(run("completed", 1))).tone).toBe("fail");
    expect(statusLook(outcomeOf(run("completed"))).tone).toBe("pass");
  });

  it("knows which runs are still going", () => {
    expect(isLive("running")).toBe(true);
    expect(isLive("completed")).toBe(false);
  });
});

it("only AI modes need a model, so a first scan works without one", () => {
  expect(MODE_KEYS.filter((key) => MODES[key].ai)).toEqual(["journey"]);
});

describe("failed AI runs", () => {
  it("says what the provider said and what to do", () => {
    const text = explainError(
      "Planner failed (non_recoverable): Request contains an invalid argument.",
    );
    expect(text).toContain("Request contains an invalid argument. BugPilot");
  });
});

describe("signing in before a run", () => {
  const event = (kind: string, payload = {}) => ({
    id: 1,
    kind,
    payload,
    created_at: "",
  });
  const asked = event("sign_in_needed", { needed: true, until: "x" });

  it("knows when the run waits for a person", () => {
    expect(signInOf([event("discovery")])).toBeUndefined();
    expect(signInOf([asked])?.result).toBeUndefined();
    const problem = event("sign_in_problem", { text: "Not yet" });
    expect(signInOf([asked, problem])?.problem).toBe("Not yet");
  });

  it("says when pages behind the login were not tested", () => {
    const gapAfter = (result: string) =>
      signInGap(signInOf([asked, event("sign_in_done", { result })]));
    expect(gapAfter("signed_in")).toBeUndefined();
    expect(gapAfter("timeout")).toContain("Nobody signed in");
    expect(
      signInGap(signInOf([event("sign_in_done", { result: "unsafe" })])),
    ).toContain("cannot prove its identity");
  });

  it("maps a click to the picture, whatever its size", () => {
    const box = { left: 100, top: 50, width: 400, height: 200 };
    expect(pointIn(box, 200, 100)).toEqual({ x: 0.25, y: 0.25 });
    expect(pointIn(box, 90, 100)).toBeUndefined();
  });

  it("passes on keys that write no text, and leaves the rest", () => {
    const key = (key: string, more = {}) =>
      handOfKey({
        key,
        shiftKey: false,
        ctrlKey: false,
        metaKey: false,
        ...more,
      });
    expect(key("Tab", { shiftKey: true })).toEqual({
      type: "key",
      key: "Shift+Tab",
    });
    expect(key("a")).toBeUndefined();
    expect(key("v", { ctrlKey: true })).toBeUndefined();
  });
});

describe("the pointer in the live browser", () => {
  const move = (number: number, kind: "move" | "click" | "type") => ({
    number,
    kind,
    x: 0.5,
    y: 0.5,
    label: "Save",
  });

  it("shows each movement once and never drops a click", () => {
    expect(waitingMoves([], [move(1, "move"), move(2, "click")], 1)).toEqual([
      move(2, "click"),
    ]);
    const many = [1, 3, 5].flatMap((n) => [
      move(n, "move"),
      move(n + 1, "click"),
    ]);
    expect(waitingMoves([], many, 0).map((item) => item.kind)).toEqual([
      "click",
      "click",
      "click",
    ]);
  });

  it("says what happens", () => {
    expect(doingNow(move(1, "click"))).toBe("Clicked “Save”");
    expect(doingNow({ ...move(1, "type"), label: "" })).toBe(
      "Filled in a field",
    );
  });
});
