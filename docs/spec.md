# Chore Time: design spec

Home Assistant custom integration for recurring chores: multiple chore lists exposed as `todo` entities, recurrence that snaps to a calendar-driven chore window, a dashboard card, and a sidebar panel.

> [!NOTE]
> Draft 2 (2027-01-01). Items marked **Decision** are recommendations that are still open. See [Open questions](#open-questions).

## Overview

A chore is a recurring task that comes due again some interval after it was last done. Chores live in **chore lists**. Each list has a **chore window** (for example Sat–Sun 07:00–18:00) that comes from a calendar, and a chore's next due date snaps to the next chore time instead of landing on an arbitrary weekday.

Each list is a normal Home Assistant `todo` entity, so the built-in to-do card, Assist, and `todo.*` actions keep working. The schedule lives in the integration's own storage, not in the item text.

## Goals

- Multiple chore lists, each with its own window (weekend, daily, and so on), read from a calendar so moving or deleting an event moves the chores with it.
- Recurrence counted from completion, snapped to the list's chore window.
- Chores are edited in a real form: name, interval, notes. No helpers, no metadata in descriptions.
- One custom card that works on every dashboard, including YAML-mode and kiosk dashboards.
- A sidebar panel that manages all lists and chores in one place.
- Survives restarts and missed time without polling or startup automations.
- An import path from a plain to-do list.

**Not goals for v1:** person tracking, assignment or rotation, points or rewards, consumable and parts tracking, syncing to external task services, notifications (exposed as events so automations can do it).

## Prior Art

Checked before building. All four are custom integrations with `todo` entities per list.

| Project | Recurrence | Window concept | UI |
| --- | --- | --- | --- |
| [Chore Calendar](https://community.home-assistant.io/t/chore-calendar-recurring-chores-integration/1016524) | Fixed, interval after completion, one-shot | Season windows, per-chore grace and pending periods | Card (auto-registered), no panel |
| [Home Tasks](https://github.com/L3t4l3s/home-tasks) (HACS default) | Fixed or from completion | None. Day-plan view shifts off-days for display only | Two cards, no panel. One config entry per list |
| [Better ToDo](https://community.home-assistant.io/t/better-todo-flexible-recurring-tasks-habits-household-rotation-for-ha/1022821) | Cron-style or after completion | "Active months" only | Card, no panel. Has rotation |
| [Home Upkeep](https://github.com/tonyroberts/home-upkeep) | From completion (default) or from due date | Allowed months only | Panel, no card. Has snooze |

None of them snap due dates to a recurring weekly window, and none ship both a card and a panel. Chore Calendar is the closest and worth reading for its pending and grace settings. The build is justified by the window model and the combined UI.

## Concepts

| Term | Meaning |
| --- | --- |
| **Chore list** | A named set of chores with one chore window. One `todo` entity |
| **Chore window** | When a list's chores are meant to be done. Comes from a calendar, a built-in weekly schedule, or nothing |
| **Window occurrence** | One run of chore-time events on consecutive days, for example one weekend (Sat event + Sun event) |
| **Chore time** | True while a chore-time event is in progress |
| **Chore** | A task in a list: name, notes, recurrence, state, history |
| **Due** | The chore needs doing. Shows unchecked |
| **Done** | Completed and waiting for its next due date |
| **Overdue** | Due since before the current occurrence started. Counts missed occurrences |

## Scheduling Model

### Recurrence types

| Type | Behavior | Example |
| --- | --- | --- |
| `interval` | Next target = completion date + N days, weeks, or months | Mow Lawn, every 2 weeks |
| `fixed` | Next target = previous target + N. Completing late does not shift the schedule | Thistle Bags, every 8 weeks |
| `manual` | Never comes due on its own. Something marks it due (an automation, or a tap) | Change Batteries |
| `once` | One-off. Archived after completion | "Fix the gate latch" |

### Window sources

Each list picks one source. All three feed the same occurrence logic.

| Source | Occurrences come from | Use |
| --- | --- | --- |
| `calendar` | Events on a calendar entity, optionally filtered by event name (for example a `calendar.chores` entity with events named "Chore Time") | A weekend list. Edit the calendar to move, add, or cancel a chore time |
| `weekly` | Weekdays plus a start and end time stored in the list | Simple lists with no calendar to maintain |
| `none` | Nothing. A chore is due on its target date | Lists without a chore time |

How the calendar source works:

- Events are read with the `calendar.get_events` action, looking 8 weeks ahead. They are re-read on startup, whenever the calendar entity changes state (an event starts or ends), and every few hours to catch edits.
- Events on consecutive days are grouped into one occurrence, so a Saturday event and a Sunday event form one weekend. Grouping is a list setting and is turned off for a list whose chore time is every day.
- A chore stores its **target date**, not a due time. Which occurrence it lands in is resolved from the calendar each time events are refreshed. Moving next weekend's event to Friday, or deleting it for a trip, moves the chores without any other action.
- If the calendar is unavailable or has no event within the look-ahead, the chore comes due on its target date, and a repair issue is raised. Chores never get stuck waiting for a calendar.

### Snapping to a window

All schedule math uses whole local dates. Time of day matters only for window start and end, so DST and late-night completions cannot shift a result.

```text
target     = anchor_date + interval          # anchor = completion date (interval) or previous target (fixed)
threshold  = target − early_tolerance        # list setting, default 3 days
occurrence = first window occurrence whose last day ≥ threshold
due_at     = occurrence.start − lead_time    # list setting, default 0
```

With `early_tolerance` at 0 this is exactly "the next chore time during or immediately after the recurrence date". A tolerance above 0 lets a chore land in a chore time that falls slightly before its date, so a chore done late does not slip a whole extra window. The default is 3 days.

`lead_time` is a per-list setting that makes chores show as due before the chore time opens, for example 13 hours to see the weekend's chores on Friday at 18:00. Both settings are edited in the panel.

Worked examples for a Sat–Sun 07:00–18:00 window, tolerance 3 days, lead time 0 (dates are January 2027):

| Completed | Every | Target | Due at |
| --- | --- | --- | --- |
| Sun Jan 3 | 1 week | Sun Jan 10 | Sat Jan 9 07:00 |
| Sat Jan 2 | 2 weeks | Sat Jan 16 | Sat Jan 16 07:00 |
| Tue Dec 29 | 2 weeks | Tue Jan 12 | Sat Jan 9 07:00 |
| Mon Jan 4 (done late) | 1 week | Mon Jan 11 | Sat Jan 9 07:00 |
| Wed Jan 6 (done midweek) | 1 week | Wed Jan 13 | Sat Jan 9 07:00 |
| Thu Jan 7 (done midweek) | 1 week | Thu Jan 14 | Sat Jan 16 07:00 |
| Sat Jan 2 | 26 weeks | Sat Jul 3 | Sat Jul 3 07:00 |

> [!NOTE]
> A weekly chore done on Wednesday is due again that Saturday, but done on Thursday it skips to the following weekend. Lowering the tolerance moves the cutoff earlier in the week.

### Chore actions

| Action | Effect |
| --- | --- |
| **Complete** | Records completion time, sets anchor, computes next target. Done |
| **Undo** | Unchecking a chore completed in the current cycle restores its previous state and anchor |
| **Snooze** | Stays on schedule but hides until the next window occurrence. Not recorded as done |
| **Skip** | Advances one interval as if done, recorded in history as skipped |
| **Mark due** | Forces the chore due now. This is how `manual` chores fire |
| **Skip this window** (list level) | Snoozes everything due in the list to the next occurrence, for weekends away |

A chore not done by the end of its occurrence stays due and carries into the next one as overdue.

### Engine

- One scheduler per config entry computes the next transition (a chore coming due, a window opening or closing) and sets a single point-in-time timer. Nothing runs every minute. The only periodic work is the slow calendar re-read.
- On startup it recomputes from stored state, so anything that came due while Home Assistant was down is due immediately.
- Pure functions in `schedule.py` with no Home Assistant imports, so the date math is unit tested in isolation.

## Home Assistant Surface

### Entities per list

Each list is a device with:

| Entity | Purpose |
| --- | --- |
| `todo.<list>` | The chores. State = number due |
| `binary_sensor.<list>_chore_time` | On during chore time |
| `sensor.<list>_next_chore_time` | Timestamp of the next window start |
| `sensor.<list>_overdue` | Count of overdue chores |

A `calendar.<list>` entity showing windows and upcoming chores is a later addition.

### To-do entity mapping

**Decision:** the to-do entity lists only chores that are *due* (unchecked) and chores *completed in the current or most recent occurrence* (checked, so progress and undo work). Chores not yet due are visible in the card's Upcoming section and in the panel.

| To-do operation | Effect on chores |
| --- | --- |
| Check an item | Complete |
| Uncheck an item | Undo, or Mark due if it was not just completed |
| Add an item | Creates a `once` chore (a per-list default can change this) |
| Rename, edit description | Renames the chore, edits its notes. The description is plain notes again |
| Reorder | Sets display order |
| Delete a `once` chore | Deletes it |
| Delete a recurring chore that is done ("Clear completed") | Hides it from the completed section. The chore is **not** deleted |
| Delete a recurring chore that is due | Rejected with an error pointing at the card or panel |

The last two rows matter because the built-in to-do card has a "Clear completed items" menu that would otherwise wipe every recurring chore.

Automations that drive a chore from a sensor keep working with plain `todo.update_item`, because `needs_action` and `completed` map to Mark due and Complete.

### Actions

`chore_time.add_chore`, `update_chore`, `remove_chore`, `complete_chore`, `skip_chore`, `snooze_chore`, `mark_due`, `skip_window`, and `get_chores` (returns data). Each targets a list's to-do entity and takes a chore name or id.

### Events

`chore_time_chore_due`, `chore_time_chore_completed`, `chore_time_chore_overdue`, each with the list and chore. These are the hook for notifications and announcements.

### Config entry and storage

- **Decision:** one config entry for the integration. Lists are data created in the panel, not separate entries, so list management stays in one UI. Entry options hold the sidebar title, icon, and whether the panel is admin-only.
- State lives in `.storage/chore_time` through the `Store` helper, versioned with migrations. Completion history goes in a second store key, capped per chore (100 entries).
- Chores have stable ids. Nothing is matched by name.

## Frontend

One TypeScript and Lit bundle, built with Vite, shipped inside the integration. The integration serves it and registers it, so there is no manual dashboard resource to add and it loads on YAML dashboards too.

### Card: `custom:chore-time-card`

For existing dashboards, including wall tablets.

- Shows one or more lists: due chores with large touch targets, overdue badge, optional Done and Upcoming sections.
- Tap to complete. Long-press or the row menu for Snooze, Skip, Edit.
- Add and Edit open a dialog with the real form: name, recurrence type, interval, notes.
- Header shows window state ("Chore time until 18:00", or "Next: Sat 07:00").
- Options: `lists`, `show_done`, `show_upcoming`, `only_during_chore_time`, `allow_manage` (off for kiosk tablets), `title`.
- Visual editor for storage-mode dashboards. Plain YAML config for the YAML dashboards.

### Panel: sidebar "Chores"

For managing everything.

- List switcher, plus create, rename, and delete lists.
- Per-list settings: window source (calendar and event name, or weekly days and times), day grouping, early tolerance, lead time, default recurrence for new items.
- Chore table: name, recurrence, state, last done, next due, overdue count. Sort and filter.
- Chore detail: edit form, history, and all actions including delete.
- Shares its components with the card, so the edit form is identical in both places.

### How it talks to the backend

WebSocket commands: `chore_time/subscribe` pushes a full snapshot on every change (the data is small), plus create, update, and delete commands for lists and chores. Checking items off goes through the same commands, not through `todo.update_item`, so the card has chore ids.

### The awkward parts, and the plan for each

| Problem | Plan |
| --- | --- |
| Home Assistant's own UI components (`ha-form`, `ha-dialog`, …) are not a stable API and are lazy-loaded, so a custom panel cannot rely on them | Own Lit components for forms, dialogs, and rows. Use only theme CSS variables plus `ha-card` and `ha-icon` |
| Getting the card loaded without a manual resource | Serve with `async_register_static_paths`, load with `frontend.add_extra_js_url`, cache-bust with the integration version |
| Sidebar panel registration | `panel_custom.async_register_panel`. A 2026.8 change added panel readiness handling, so check the current developer docs when implementing |
| Browser caches holding an old bundle after an update | Version query string, plus a version check between bundle and backend that shows a "reload" banner on mismatch |

## Milestones

| # | Deliverable | Usable result |
| --- | --- | --- |
| M0 | Repo scaffold, CI, empty integration that loads | Installs through HACS |
| M1 | Model, store, schedule math with tests, to-do entity, chore-time sensors, actions | Works with the built-in to-do card and actions |
| M2 | WebSocket API and the card | Daily use from dashboards |
| M3 | Sidebar panel | Full management UI |
| M4 | Import action, cutover, retire legacy | Old setup gone |
| M5 | Later: linked-entity chores (due while a sensor is on), calendar entity, assignment and rotation, consumables | |

## Importing from a plain to-do list

A one-time import action reads an existing to-do list and creates a chore per item, keeping each item's done or due state and its completion time. Interval and next-date hints in the item description (`weeks: N, next: <unix ts>`) are parsed when present.

## Open questions

- **Early tolerance default:** 0 ("during or immediately after", a chore done late waits a full extra window) or 3 days? The spec assumes 3, editable per list.
- **Midweek completions:** confirm the two midweek rows in the examples table.
- **Panel access:** admin-only, or everyone?
- **License**, before the repo goes public.
