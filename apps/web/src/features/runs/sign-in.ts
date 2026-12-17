import type { Schemas } from "~/shared/api/client";
import type { RunEvent } from "~/shared/api/stream";

export type Hand = Schemas["SignInInput"]["hands"][number];

export type SignInState = {
  /** The run waits for a person until this time. */
  until: string;
  /** Without a sign-in there is nothing to see. Otherwise the site only offers one. */
  needed: boolean;
  /** The chosen login no longer works. */
  expired: boolean;
  /** The project has a login that can be used again. */
  saved: boolean;
  problem?: string;
  result?: "signed_in" | "skipped" | "timeout" | "cancelled" | "unsafe";
};

/** Where the sign-in before a run stands. Undefined when the site did not ask for one. */
export function signInOf(events: RunEvent[]): SignInState | undefined {
  let state: SignInState | undefined;
  for (const { kind, payload } of events) {
    if (kind === "sign_in_needed") state = payload as unknown as SignInState;
    else if (kind === "sign_in_problem" && state)
      state = { ...state, problem: String(payload.text) };
    else if (kind === "sign_in_done") {
      const result = payload.result as SignInState["result"] | "failed";
      if (result === "unsafe")
        state = { until: "", needed: true, expired: false, saved: false };
      if (state && result !== "failed") state = { ...state, result };
    }
  }
  return state;
}

/** What a reader of the results has to know. Nothing when somebody signed in. */
export function signInGap(state: SignInState | undefined) {
  if (!state?.needed || !state.result || state.result === "signed_in")
    return undefined;
  return state.result === "unsafe"
    ? "The site asks for a sign-in, but it cannot prove its identity, so BugPilot did not ask you for a password. Only pages open to visitors were tested."
    : "Nobody signed in, so only pages open to visitors were tested.";
}

const KEYS = new Set([
  "Enter",
  "Tab",
  "Backspace",
  "Delete",
  "Home",
  "End",
  "ArrowLeft",
  "ArrowRight",
  "ArrowUp",
  "ArrowDown",
]);

/** The action for a key that does not write text. Undefined leaves the key to the page. */
export function handOfKey(event: {
  key: string;
  shiftKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
}): Hand | undefined {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a")
    return { type: "key", key: "ControlOrMeta+a" };
  if (!KEYS.has(event.key) || event.ctrlKey || event.metaKey) return undefined;
  const key = event.key === "Tab" && event.shiftKey ? "Shift+Tab" : event.key;
  return { type: "key", key } as Hand;
}

/** A point on the screen as parts of the picture. Undefined when it is beside the picture. */
export function pointIn(
  box: { left: number; top: number; width: number; height: number },
  x: number,
  y: number,
) {
  const point = {
    x: (x - box.left) / box.width,
    y: (y - box.top) / box.height,
  };
  return point.x >= 0 && point.x <= 1 && point.y >= 0 && point.y <= 1
    ? point
    : undefined;
}
