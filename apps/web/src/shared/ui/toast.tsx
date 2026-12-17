import { Check, TriangleAlert } from "lucide-react";
import { useSyncExternalStore } from "react";

type Toast = { id: number; tone: "done" | "error"; text: string };

let toasts: Toast[] = [];
let nextId = 1;
const none: Toast[] = [];
const listeners = new Set<() => void>();

function update(next: Toast[]) {
  toasts = next;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function toast(text: string, tone: Toast["tone"] = "done") {
  const id = nextId++;
  update([...toasts.slice(-2), { id, tone, text }]);
  setTimeout(
    () => update(toasts.filter((item) => item.id !== id)),
    tone === "error" ? 8000 : 4000,
  );
}

export const toastError = (error: unknown) =>
  toast(
    error instanceof Error ? error.message : "Something went wrong. Try again.",
    "error",
  );

export function Toaster() {
  const shown = useSyncExternalStore(
    subscribe,
    () => toasts,
    () => none,
  );
  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed inset-x-4 bottom-4 z-50 grid justify-items-center gap-2 sm:justify-items-end"
    >
      {shown.map((item) => (
        <div
          key={item.id}
          className="pointer-events-auto flex max-w-md animate-[enter_160ms_ease-out] items-start gap-2.5 rounded-lg bg-surface px-4 py-3 shadow-floating"
        >
          {item.tone === "done" ? (
            <Check className="mt-0.5 size-4 shrink-0 text-pass" aria-hidden />
          ) : (
            <TriangleAlert
              className="mt-0.5 size-4 shrink-0 text-fail"
              aria-hidden
            />
          )}
          <span className="min-w-0 [overflow-wrap:anywhere]">{item.text}</span>
        </div>
      ))}
    </div>
  );
}
