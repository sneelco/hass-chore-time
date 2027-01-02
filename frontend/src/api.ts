// The backend's commands.

import type {
  ChoreAction,
  HistoryEntry,
  HomeAssistant,
  ListSettings,
  Recurrence,
  Unit,
} from "./types";

export interface ChoreSettings {
  name: string;
  notes: string;
  recurrence: Recurrence;
  every: number;
  unit: Unit;
  /** A date, as YYYY-MM-DD. */
  next_due: string;
}

export const createList = (hass: HomeAssistant, settings: Partial<ListSettings>) =>
  hass.callWS<{ list_id: string }>({ type: "chore_time/list/create", ...settings });

export const updateList = (
  hass: HomeAssistant,
  listId: string,
  settings: Partial<ListSettings>,
) => hass.callWS<void>({ type: "chore_time/list/update", list_id: listId, ...settings });

export const deleteList = (hass: HomeAssistant, listId: string) =>
  hass.callWS<void>({ type: "chore_time/list/delete", list_id: listId });

export const skipWindow = (hass: HomeAssistant, listId: string) =>
  hass.callWS<void>({ type: "chore_time/list/skip_window", list_id: listId });

export const addChore = (
  hass: HomeAssistant,
  listId: string,
  settings: Partial<ChoreSettings>,
) =>
  hass.callWS<{ chore_id: string }>({
    type: "chore_time/chore/add",
    list_id: listId,
    ...settings,
  });

export const updateChore = (
  hass: HomeAssistant,
  listId: string,
  choreId: string,
  settings: Partial<ChoreSettings>,
) =>
  hass.callWS<void>({
    type: "chore_time/chore/update",
    list_id: listId,
    chore_id: choreId,
    ...settings,
  });

export const removeChore = (hass: HomeAssistant, listId: string, choreId: string) =>
  hass.callWS<void>({
    type: "chore_time/chore/remove",
    list_id: listId,
    chore_id: choreId,
  });

export const choreAction = (
  hass: HomeAssistant,
  listId: string,
  choreId: string,
  action: ChoreAction,
) =>
  hass.callWS<void>({
    type: "chore_time/chore/action",
    list_id: listId,
    chore_id: choreId,
    action,
  });

export const choreHistory = async (
  hass: HomeAssistant,
  listId: string,
  choreId: string,
): Promise<HistoryEntry[]> =>
  (
    await hass.callWS<{ history: HistoryEntry[] }>({
      type: "chore_time/chore/history",
      list_id: listId,
      chore_id: choreId,
    })
  ).history;
