export type RunEvent = {
  id: number;
  kind: string;
  payload: Record<string, unknown>;
  created_at: string;
};

/** Every event of a run after the given one, and new ones as they happen. */
export const readRunEvents = (
  runId: string,
  after: number,
  signal: AbortSignal,
  receive: (events: RunEvent[]) => void,
) =>
  readStream<RunEvent>(`/api/runs/${runId}/events`, signal, receive, {
    "last-event-id": String(after),
  });

/** One movement of the run's pointer. Positions are parts of the picture, from 0 to 1. */
export type PointerMove = {
  number: number;
  kind: "move" | "click" | "type";
  x: number;
  y: number;
  /** The name of the button or field. */
  label: string;
};
export type LivePicture = { image: string | null; hands: PointerMove[] };

/** Pictures of the run's browser as base64 JPEG. Null when no browser is open. */
export const readLivePictures = (
  runId: string,
  signal: AbortSignal,
  receive: (picture: LivePicture) => void,
) =>
  readStream<LivePicture>(
    `/api/runs/${runId}/live`,
    signal,
    // Only the newest one matters when several arrive together.
    (pictures) => receive(pictures.at(-1) ?? { image: null, hands: [] }),
  );

/**
 * Read one server-sent event response until the server closes it.
 * `fetch` rather than EventSource: EventSource reconnects forever after a run has ended.
 */
async function readStream<T>(
  path: string,
  signal: AbortSignal,
  receive: (items: T[]) => void,
  headers: Record<string, string> = {},
) {
  const response = await fetch(path, {
    signal,
    headers: { accept: "text/event-stream", ...headers },
  });
  if (!response.ok || !response.body)
    throw new Error(`Event stream failed (${response.status})`);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    const events = frames.flatMap((frame) => {
      const data = frame
        .split("\n")
        .filter((line) => line.startsWith("data: "))
        .map((line) => line.slice("data: ".length))
        .join("\n");
      return data ? [JSON.parse(data) as T] : [];
    });
    if (events.length) receive(events);
  }
}
