import { queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type Schedule = Schemas["ScheduleView"];
export type ScheduleInput = Schemas["ScheduleInput"];
export type Channel = Schemas["ChannelView"];
export type ChannelInput = Schemas["ChannelInput"];

const path = (project_id: string) => ({ params: { path: { project_id } } });

export const schedulesQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "schedules"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/schedules", path(id))),
  });

export const channelsQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "notifications"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/notifications", path(id))),
    // A message leaves within seconds, so show how it went.
    refetchInterval: ({ state }) =>
      state.data?.some((item) => item.last_delivery?.status === "pending")
        ? 3000
        : false,
  });

const DAYS = [
  "Sunday",
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
];
export type Rhythm = "daily" | "weekdays" | "weekly" | "hours" | "custom";

/** Cron in words, for the patterns people use most. Anything else stays cron. */
export function readCron(cron: string) {
  const [minute = "", hour = "", day, month, weekday = ""] = cron.split(" ");
  const time = `${hour.padStart(2, "0")}:${minute.padStart(2, "0")}`;
  const plain = /^\d+$/.test(minute) && day === "*" && month === "*";
  const every = hour.match(/^\*\/(\d+)$/)?.[1];
  let rhythm: Rhythm = "custom";
  if (plain && every && weekday === "*") rhythm = "hours";
  else if (plain && /^\d+$/.test(hour)) {
    if (weekday === "*") rhythm = "daily";
    else if (weekday === "1-5") rhythm = "weekdays";
    else if (/^[0-6]$/.test(weekday)) rhythm = "weekly";
  }
  const words: Record<Rhythm, string> = {
    daily: `Every day at ${time}`,
    weekdays: `Monday to Friday at ${time}`,
    weekly: `Every ${DAYS[Number(weekday)]} at ${time}`,
    hours: `Every ${every} hours`,
    custom: `Cron ${cron}`,
  };
  return {
    rhythm,
    time: rhythm === "custom" || rhythm === "hours" ? "06:00" : time,
    day: rhythm === "weekly" ? weekday : "1",
    hours: every ?? "6",
    words: words[rhythm],
  };
}

export function writeCron(values: {
  rhythm: Rhythm;
  time: string;
  day: string;
  hours: string;
  cron: string;
}) {
  const [hour, minute] = values.time.split(":").map(Number);
  switch (values.rhythm) {
    case "daily":
      return `${minute} ${hour} * * *`;
    case "weekdays":
      return `${minute} ${hour} * * 1-5`;
    case "weekly":
      return `${minute} ${hour} * * ${values.day}`;
    case "hours":
      return `0 */${values.hours} * * *`;
    default:
      return values.cron.trim();
  }
}

export { DAYS };
