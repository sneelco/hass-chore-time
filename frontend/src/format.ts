// Turning the backend's data into text.
//
// Times are shown in Home Assistant's time zone, not the browser's. Chore time
// is defined there, and "Saturday 07:00" must read the same on every device.

import type { Chore, ChoreList, HomeAssistant, Weekday } from "./types";
import { WEEKDAYS } from "./types";

const DAY_MS = 86_400_000;

function language(hass: HomeAssistant): string {
  return hass.locale?.language ?? hass.language ?? "en";
}

function hour12(hass: HomeAssistant): boolean | undefined {
  const format = hass.locale?.time_format;
  return format === "12" ? true : format === "24" ? false : undefined;
}

/** The calendar day of a moment in Home Assistant's time zone, as a day count. */
function dayNumber(hass: HomeAssistant, moment: Date): number {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: hass.config.time_zone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(moment);
  return Math.round(Date.parse(`${parts}T00:00:00Z`) / DAY_MS);
}

export function formatTime(hass: HomeAssistant, iso: string): string {
  return new Intl.DateTimeFormat(language(hass), {
    timeZone: hass.config.time_zone,
    hour: "numeric",
    minute: "2-digit",
    hour12: hour12(hass),
  }).format(new Date(iso));
}

/** "Today", "Tomorrow", "Sat", or "Jan 15" for a moment. */
export function formatDay(hass: HomeAssistant, iso: string, now = new Date()): string {
  const moment = new Date(iso);
  const days = dayNumber(hass, moment) - dayNumber(hass, now);
  if (days === 0) return "Today";
  if (days === 1) return "Tomorrow";
  if (days === -1) return "Yesterday";
  const options: Intl.DateTimeFormatOptions =
    days > 1 && days < 7
      ? { weekday: "long" }
      : { month: "short", day: "numeric", ...(Math.abs(days) > 300 && { year: "numeric" }) };
  return new Intl.DateTimeFormat(language(hass), {
    timeZone: hass.config.time_zone,
    ...options,
  }).format(moment);
}

/** A day and a time, leaving out a time of midnight. */
export function formatWhen(hass: HomeAssistant, iso: string, now = new Date()): string {
  const day = formatDay(hass, iso, now);
  const midnight =
    new Intl.DateTimeFormat("en-GB", {
      timeZone: hass.config.time_zone,
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso)) === "00:00";
  return midnight ? day : `${day} ${formatTime(hass, iso)}`;
}

/** A date and time in full, for history. */
export function formatFull(hass: HomeAssistant, iso: string): string {
  return new Intl.DateTimeFormat(language(hass), {
    timeZone: hass.config.time_zone,
    dateStyle: "medium",
    timeStyle: "short",
    hour12: hour12(hass),
  }).format(new Date(iso));
}

/** A time of day such as "07:00:00", in the user's time format. */
export function formatClock(hass: HomeAssistant, time: string): string {
  const [hours = 0, minutes = 0] = time.split(":").map(Number);
  return new Intl.DateTimeFormat(language(hass), {
    timeZone: "UTC",
    hour: "numeric",
    minute: "2-digit",
    hour12: hour12(hass),
  }).format(new Date(Date.UTC(2000, 0, 1, hours, minutes)));
}

export function weekdayName(
  hass: HomeAssistant,
  day: Weekday,
  width: "short" | "long" = "short",
): string {
  // 2024-01-01 was a Monday.
  return new Intl.DateTimeFormat(language(hass), {
    timeZone: "UTC",
    weekday: width,
  }).format(new Date(Date.UTC(2024, 0, 1 + WEEKDAYS.indexOf(day))));
}

export function recurrenceText(chore: Pick<Chore, "recurrence" | "every" | "unit">): string {
  if (chore.recurrence === "manual") return "When marked due";
  if (chore.recurrence === "once") return "One-off";
  const unit = chore.every === 1 ? chore.unit.slice(0, -1) : `${chore.every} ${chore.unit}`;
  return chore.recurrence === "fixed" ? `Every ${unit}, on schedule` : `Every ${unit}`;
}

/** What a list's chore time is, as configured. */
export function windowText(hass: HomeAssistant, list: ChoreList): string {
  if (list.window_source === "weekly") {
    const days = list.weekdays.map((day) => weekdayName(hass, day)).join(", ");
    const allDay = list.start_time === list.end_time;
    return allDay
      ? `${days}, all day`
      : `${days}, ${formatClock(hass, list.start_time)} – ${formatClock(hass, list.end_time)}`;
  }
  if (list.window_source === "calendar") {
    const calendar = list.calendar
      ? (hass.states[list.calendar]?.attributes.friendly_name ?? list.calendar)
      : "no calendar";
    return list.event_name
      ? `"${list.event_name}" events in ${calendar}`
      : `Events in ${calendar}`;
  }
  return "No chore time. Chores come due on their day";
}

/** Where a list's chore time stands right now. */
export function windowStatus(hass: HomeAssistant, list: ChoreList): string {
  if (list.window_source === "none") return "";
  if (list.chore_time) {
    const until = formatWhen(hass, list.chore_time.end).replace(/^Today /, "");
    return `Chore time until ${lowerFirst(until)}`;
  }
  if (list.next_chore_time) {
    return `Next chore time ${lowerFirst(formatWhen(hass, list.next_chore_time))}`;
  }
  return "No chore time coming up";
}

/** Lower-case "Today" and "Tomorrow" mid-sentence, but not weekday names. */
function lowerFirst(text: string): string {
  return text.replace(/^(Today|Tomorrow|Yesterday)/, (word) => word.toLowerCase());
}

/** A chore's state in a few words. */
export function statusText(hass: HomeAssistant, chore: Chore): string {
  if (chore.status === "due") {
    if (chore.missed > 0) {
      return chore.missed === 1 ? "Overdue" : `Overdue, missed ${chore.missed} chore times`;
    }
    return "Due";
  }
  const back = chore.next_due ? lowerFirst(formatWhen(hass, chore.next_due)) : "";
  if (chore.status === "snoozed") return back ? `Snoozed until ${back}` : "Snoozed";
  if (back) return `Due ${back}`;
  return chore.recurrence === "manual" ? "Waiting to be marked due" : "Done";
}

export const dueChores = (list: ChoreList): Chore[] =>
  list.chores.filter((chore) => chore.status === "due");

export const overdueCount = (list: ChoreList): number =>
  list.chores.filter((chore) => chore.overdue).length;
