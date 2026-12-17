import { useHydrated } from "@tanstack/react-router";
import { formatRelative, parseDate } from "~/shared/lib/format";
import { useNow } from "~/shared/lib/hooks";

const full = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

export const formatDateTime = (value: string) => full.format(parseDate(value));

/** The server cannot know the reader's time zone, so the text is replaced once the page is live. */
export function Time({
  value,
  relative = false,
}: {
  value: string;
  relative?: boolean;
}) {
  const hydrated = useHydrated();
  const now = useNow(relative ? 30_000 : null);
  return (
    <time
      key={String(hydrated)}
      dateTime={parseDate(value).toISOString()}
      title={formatDateTime(value)}
      suppressHydrationWarning
    >
      {relative ? formatRelative(value, now) : formatDateTime(value)}
    </time>
  );
}
