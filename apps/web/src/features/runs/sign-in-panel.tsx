import { useMutation } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import { formatClock, parseDate } from "~/shared/lib/format";
import { useNow } from "~/shared/lib/hooks";
import { Button } from "~/shared/ui/button";
import { Choice } from "~/shared/ui/field";
import { Notice } from "~/shared/ui/layout";
import type { Hand, SignInState } from "./sign-in";

/** Actions that happen close together are sent as one request, and always in order. */
const SEND_EVERY = 300;

const send = (runId: string, hands: Hand[]) =>
  unwrap(
    api.POST("/runs/{run_id}/sign-in", {
      params: { path: { run_id: runId } },
      body: { hands },
    }),
  );

/** Passes clicks and keys on to the browser of a run that waits for a sign-in. */
export function useHands(runId: string) {
  const waiting = useRef<Hand[]>([]);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const [lost, setLost] = useState(false);
  useEffect(() => () => clearTimeout(timer.current), []);

  const flush = useCallback(async () => {
    const hands = waiting.current.splice(0, 50);
    if (hands.length) {
      try {
        await send(runId, hands);
        setLost(false);
      } catch {
        setLost(true);
      }
    }
    timer.current = waiting.current.length
      ? setTimeout(flush, SEND_EVERY)
      : undefined;
  }, [runId]);

  const act = useCallback(
    (hand: Hand) => {
      const last = waiting.current.at(-1);
      if (hand.type === "text" && last?.type === "text")
        last.text = (last.text + hand.text).slice(0, 500);
      else if (hand.type === "scroll" && last?.type === "scroll")
        last.by = Math.max(-5000, Math.min(5000, last.by + hand.by));
      else waiting.current.push(hand);
      timer.current ??= setTimeout(flush, SEND_EVERY);
    },
    [flush],
  );
  return { act, lost };
}

export function SignInPanel({
  runId,
  state,
  lost,
}: {
  runId: string;
  state: SignInState;
  lost: boolean;
}) {
  const [keep, setKeep] = useState(false);
  const now = useNow(1000) || 0;
  const left = Math.max(0, (parseDate(state.until).getTime() - now) / 1000);
  const finish = useMutation({
    mutationFn: (type: "done" | "saved" | "skip") =>
      send(runId, [{ type, keep: type === "done" && keep }]),
  });
  return (
    <div className="grid content-start gap-4 p-4">
      <div role="alert" className="grid gap-1.5">
        <h2 className="font-medium">
          {state.needed
            ? "This site needs a sign-in"
            : "This site offers a sign-in"}
        </h2>
        <p className="text-ink-2">
          {state.expired && "The chosen login no longer works. "}
          Sign in to test the pages behind it too.
        </p>
      </div>
      <ol className="grid list-decimal gap-1.5 pl-5 text-ink-2">
        <li>Click a field in the live browser and type.</li>
        <li>Tick any boxes and finish signing in there.</li>
        <li>Then press “I am signed in”.</li>
      </ol>
      {state.problem && (
        <Notice tone="warning" role="status">
          {state.problem}.
        </Notice>
      )}
      {(finish.error || lost) && (
        <Notice tone="error">
          {finish.error?.message ??
            "Your last input did not reach the browser. Try it again."}
        </Notice>
      )}
      <Choice
        kind="checkbox"
        label="Keep this login for later runs"
        hint="It is stored encrypted. Otherwise it is deleted when this run ends."
        checked={keep}
        onChange={(event) => setKeep(event.target.checked)}
      />
      <div className="grid gap-2">
        <Button
          tone="solid"
          needs="run"
          pending={finish.isPending && finish.variables === "done"}
          onClick={() => finish.mutate("done")}
        >
          I am signed in
        </Button>
        {state.saved && (
          <Button
            needs="run"
            pending={finish.isPending && finish.variables === "saved"}
            onClick={() => finish.mutate("saved")}
          >
            Use the saved login
          </Button>
        )}
        <Button
          needs="run"
          pending={finish.isPending && finish.variables === "skip"}
          onClick={() => finish.mutate("skip")}
        >
          Continue without signing in
        </Button>
      </div>
      <p className="text-sm text-ink-3">
        Use a test account. The run signs in as that account and can change what
        it may change. It waits another{" "}
        <span className="font-mono">{formatClock(left)}</span>.
      </p>
    </div>
  );
}
