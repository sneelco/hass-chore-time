// The data the backend sends, and the little of Home Assistant that is used.

export type Recurrence = "interval" | "fixed" | "manual" | "once";
export type Unit = "days" | "weeks" | "months";
export type ChoreStatus = "due" | "done" | "snoozed";
export type WindowSource = "none" | "weekly" | "calendar";
export type ChoreAction = "complete" | "undo" | "skip" | "snooze" | "mark_due";

export const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
export type Weekday = (typeof WEEKDAYS)[number];

export interface Chore {
  id: string;
  name: string;
  notes: string;
  recurrence: Recurrence;
  every: number;
  unit: Unit;
  status: ChoreStatus;
  overdue: boolean;
  /** Chore times that ended while the chore was due. */
  missed: number;
  due_since: string | null;
  last_completed: string | null;
  /** The day it is next meant to be done, before snapping to a chore time. */
  target: string | null;
  /** When it will show up as due. */
  next_due: string | null;
  can_undo: boolean;
}

/** List settings, named as the backend's commands name them. */
export interface ListSettings {
  name: string;
  window_source: WindowSource;
  calendar: string | null;
  event_name: string;
  weekdays: Weekday[];
  start_time: string;
  end_time: string;
  group_consecutive_days: boolean;
  early_tolerance_days: number;
  lead_days: number;
}

export interface ChoreList extends ListSettings {
  id: string;
  entity_id: string | null;
  /** False while a calendar list's calendar cannot be read. */
  source_ok: boolean;
  /** The chore time in progress. */
  chore_time: { start: string; end: string } | null;
  next_chore_time: string | null;
  chores: Chore[];
}

export interface Snapshot {
  loaded: boolean;
  bundle_version: string | null;
  lists: ChoreList[];
}

export interface HistoryEntry {
  at: string;
  action: string;
}

export interface Connection {
  subscribeMessage<T>(
    callback: (message: T) => void,
    message: { type: string },
    options?: { resubscribe?: boolean },
  ): Promise<() => Promise<void> | void>;
  addEventListener(type: "ready" | "disconnected", listener: () => void): void;
}

export interface HomeAssistant {
  connection: Connection;
  callWS<T>(message: { type: string; [key: string]: unknown }): Promise<T>;
  states: Record<string, { attributes: { friendly_name?: string } }>;
  entities?: Record<string, { platform?: string }>;
  user?: { is_admin: boolean };
  locale?: { language: string; time_format?: string };
  language?: string;
  config: { time_zone: string };
  dockedSidebar?: string;
}

export interface CardConfig {
  type: string;
  title?: string;
  /** To-do entity ids, list names or list ids. Leave out for every list. */
  lists?: string[];
  show_done?: boolean;
  show_upcoming?: boolean;
  only_during_chore_time?: boolean;
  allow_manage?: boolean;
}
