const number = new Intl.NumberFormat("en-US");
export const formatNumber = (value: number) => number.format(value);

export const plural = (count: number, one: string, many = `${one}s`) =>
  `${formatNumber(count)} ${count === 1 ? one : many}`;

export function formatDuration(seconds: number) {
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  return whole % 60 ? `${minutes}m ${whole % 60}s` : `${minutes}m`;
}

export const formatMilliseconds = (value: number) =>
  value < 1000 ? `${value} ms` : `${(value / 1000).toFixed(1)}s`;

/** 0:18, 12:04: for a clock that is still counting. */
export function formatClock(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

export const formatUsd = (value: number) =>
  value === 0
    ? "$0"
    : value < 0.01
      ? `$${value.toFixed(4)}`
      : `$${value.toFixed(2)}`;

export const formatPercent = (ratio: number) => `${Math.round(ratio * 100)}%`;

/** The API stores UTC; some drivers return it without an offset. */
export const parseDate = (value: string) =>
  new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`);

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];
const relative = new Intl.RelativeTimeFormat("en-US", { numeric: "auto" });

export function formatRelative(value: string, now: number) {
  const seconds = (parseDate(value).getTime() - now) / 1000;
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size)
      return relative.format(Math.round(seconds / size), unit);
  }
  return "just now";
}

/** Path and query of a page, as a person would recognise it within one site. */
export function pagePath(url: string | null | undefined) {
  if (!url) return "/";
  try {
    const parsed = new URL(url);
    return decodeURI(parsed.pathname + parsed.search) || "/";
  } catch {
    return url;
  }
}

export function hostOf(url: string) {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

/** "missing_title" or "missing-title" to "Missing title". */
export function humanize(value: string) {
  const words = value.replaceAll(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
