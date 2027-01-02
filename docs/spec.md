# Chore Time: design spec

Home Assistant custom integration for recurring chores: multiple chore lists exposed as `todo` entities, recurrence that snaps to a calendar-driven chore window, a dashboard card, and a sidebar panel.

> [!NOTE]
> Draft 4 (2027-01-01). The backend (M1), the card (M2) and the panel (M3) are implemented. See [Open questions](#open-questions) for what is left.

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

- Events are read with the `calendar.get_events` action, from 4 weeks back to 8 weeks ahead. The look-ahead stretches to cover the furthest chore, up to 2 years, so a chore with a 6 month interval shows its real due time. They are re-read on startup, whenever the calendar entity changes state (an event starts or ends), and every few hours to catch edits.
- Events on consecutive days are grouped into one occurrence, so a Saturday event and a Sunday event form one weekend. Grouping is a list setting and is turned off for a list whose chore time is every day.
- A chore stores its **target date**, not a due time. Which occurrence it lands in is resolved from the calendar each time events are refreshed. Moving next weekend's event to Friday, or deleting it for a trip, moves the chores without any other action.
- If the calendar cannot be read, chores are held for a 1 hour grace period, so a restart never makes chores due early, and the read is retried every 5 minutes. After the grace period, or when the calendar simply has no matching event coming up, chores come due on their target date and a repair issue is raised. Chores never get stuck waiting for a calendar.

### Snapping to a window

All schedule math uses whole local dates. Time of day matters only for when chore time opens and closes, so DST and late-night completions cannot shift a result.

```text
target     = anchor_date + interval          # anchor = completion date (interval) or previous target (fixed)
occurrence = the chore time that is on during the target date, or else
             the last one that ended before it, if no more than early_tolerance days before, or else
             the first one after it
             (always skipping any that was already showing on the completion day)
due_at     = occurrence.start                               # lead_days = 0
           = 00:00, lead_days before the occurrence's first day   # lead_days ≥ 1
```

- **Early tolerance** (`early_tolerance_days`, per list, default 3) is how many days before its date a chore may come due so that it lands in a chore time. At 0 the rule is "the next chore time during or after the date", and a chore done late waits a whole extra window.
- **A chore time on the date itself always wins.** The tolerance only reaches back when the date falls between chore times. This matters for lists whose chore times are closer together than the tolerance, such as Wednesday and Saturday: a chore dated Saturday is due on Saturday, not on the Wednesday before.
- **The tolerance is capped at just under half the interval.** A chore that repeats every 2 days gets a tolerance of 0, every 5 days gets 2, and a week or longer gets the full 3. Without the cap a short-interval chore would come due again the moment it was completed.
- **A chore never comes due twice in one chore time.** An occurrence that was already showing on the day the chore was completed is skipped.
- **Lead days** (`lead_days`, per list, default 0) show chores as due before chore time opens. With 1, a weekend's chores are due from Friday 00:00. With 0 they are due when chore time opens.
- If no occurrence matches, the chore is due at the start of its target date.
- A list with no window uses the target date as it is: no tolerance and no lead.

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
| **Undo** | Restores the state from before the last complete, skip, or snooze. With nothing to restore, it marks the chore due |
| **Snooze** | Hides a due chore until the next chore time starts showing. Not recorded as done. It returns still counting what it missed |
| **Skip** | Advances one interval as if done, recorded in history as skipped |
| **Mark due** | Forces the chore due now. This is how `manual` chores fire |
| **Skip this window** (list level) | Snoozes everything due in the list to the next occurrence, for weekends away |

A chore not done by the end of its occurrence stays due and carries into the next one as overdue. Each chore time that ends while it is due adds one to its missed count.

A `manual` chore starts out not due. A completed `once` chore is kept for 7 days so it can be undone, then removed.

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

Every chore is an item, whatever its state. A due chore is unchecked. Done and snoozed chores are checked. This is how a plain to-do list used for chores behaves, so automations that call `todo.update_item` by name keep working, and a card that hides checked items shows exactly what is due.

Draft 2 listed only due and recently completed chores. That was dropped: the to-do actions can only find items that are listed, so hiding chores that are not due would have broken every automation that addresses a chore by name.

| To-do operation | Effect on chores |
| --- | --- |
| Check an item | Complete |
| Uncheck an item | Undo. With nothing to undo it marks the chore due, which is how an automation fires a `manual` chore |
| Add an item | Creates a `once` chore, due now |
| Rename, edit description | Renames the chore, edits its notes. The description is plain notes again |
| Reorder | Sets display order |
| Delete a `once` chore | Deletes it |
| Delete a recurring chore that is not due (includes "Clear completed") | Ignored. The chore stays |
| Delete a recurring chore that is due | Rejected with an error pointing at `chore_time.remove_chore` |

The last two rows matter because the built-in to-do card has a "Clear completed items" menu that would otherwise wipe every recurring chore that is not due.

### Actions

Managing, admin-only:

- `chore_time.create_list` creates a list. `update_list` and `delete_list` target a list's to-do entity.
- `add_chore`, `update_chore` and `remove_chore` target a list's to-do entity.

Doing chores, for every user: `complete_chore`, `skip_chore`, `snooze_chore`, `mark_due`, `skip_window`, and `get_chores`, which returns every chore with its state, target date and next due time. Chore actions take the chore's name or id.

### Events

`chore_time_chore_due`, `chore_time_chore_completed`, `chore_time_chore_overdue`, each with the list and chore. These are the hook for notifications and announcements.

### Config entry and storage

- One config entry for the integration. Lists are data, created with `chore_time.create_list` and later from the panel, so list management stays in one UI.
- The panel and every management command are admin-only. Completing, snoozing and skipping are open to every user.
- State lives in `.storage/chore_time` through the `Store` helper, versioned with migrations. History is in `.storage/chore_time.history`, capped at 100 entries per chore.
- Chores have stable ids. Names are unique within a list, and list names are unique, ignoring case.

## Frontend

One TypeScript and Lit bundle, built with Vite, shipped inside the integration. The integration serves it and registers it, so there is no manual dashboard resource to add and it loads on YAML dashboards too. Built in M2 and M3.

### Card: `custom:chore-time-card`

For existing dashboards, including the wall tablets.

- Shows one or more lists. Each has a heading with where its chore time stands ("Chore time until 6:00 PM", or "Next chore time Saturday 7:00 AM") and an overdue count.
- Due chores are rows with large touch targets. Tap a row to complete it. A bar at the bottom of the card offers Undo for six seconds.
- The menu on a row opens the chore: Done, Snooze, Skip, and for administrators the form with name, repeat, interval, next date and notes, plus Delete and the history.
- Optional sections: Done (completed in the last day or during this chore time) and Coming up (the next five chores that are not due).
- Options: `lists` (to-do entities or names, default every list), `title`, `show_done`, `show_upcoming`, `only_during_chore_time`, `allow_manage` (off for kiosk tablets).
- The visual editor is Home Assistant's own form, declared with `getConfigForm()`. The card is offered in the card picker and suggested for a list's to-do entity.

### Panel: sidebar "Chores"

For managing everything. Administrators only.

- A tab per list with its due count, and New list.
- List settings: name, chore time source (calendar and event name, or weekly days and times, or none), day grouping, lead days, early tolerance. Delete list, with a second click to confirm.
- Chore table: name and notes, state, repeat, last done, next due. Search, filter by due or not due, sort by any of those. A tick in the row completes a due chore.
- A row opens the same chore dialog as the card.
- Skip this chore time snoozes everything that is due.

Not built: reordering chores (the built-in to-do card can), and a default recurrence for new chores per list.

### How it talks to the backend

WebSocket commands. `chore_time/subscribe` pushes a full snapshot on every change, because the data is small and a snapshot keeps merge logic out of the frontend. The rest are commands for lists (`list/create`, `list/update`, `list/delete`, `list/skip_window`) and chores (`chore/add`, `chore/update`, `chore/remove`, `chore/action`, `chore/history`). Managing is admin-only. Doing chores is for everyone. Ticking a chore off goes through these commands, not `todo.update_item`, so the frontend works with chore ids.

One subscription is shared by every card and the panel on a page. It is set up again after the connection drops, and retried while the integration is still loading after a restart.

### The awkward parts, and how each was handled

| Problem | Handling |
| --- | --- |
| Home Assistant's own UI components (`ha-form`, `ha-dialog`, …) are not a stable API and are lazy-loaded, so a custom panel cannot rely on them | Own Lit components for forms, dialogs and rows, with the browser's `<dialog>`. Only theme CSS variables, `ha-card` and `ha-icon` are used |
| Getting the card loaded without a manual resource | Served with `async_register_static_paths`, loaded with `frontend.add_extra_js_url` |
| Sidebar panel registration | `panel_custom.async_register_panel`, removed again on unload |
| Browser caches holding an old bundle after an update | A hash of the bundle is part of its URL. Every snapshot carries the hash the backend serves now, and a page running another one shows "Chore Time was updated. Reload" |
| The bundle is built, not committed | `scripts/build-frontend` builds with npm, or in a Node container. A copy without the bundle logs a warning and works without its own UI. A release carries it: pushing a `v*` tag builds `chore_time.zip` with `scripts/package`, and the Marketplace in Home Assistant installs that archive |

## Milestones

| # | Deliverable | Usable result |
| --- | --- | --- |
| M0 | Repo scaffold, CI, empty integration that loads | Done |
| M1 | Model, store, schedule math with tests, to-do entity, chore-time sensors, actions | Implemented. Works with the built-in to-do card and actions |
| M2 | WebSocket API and the card | Implemented. Daily use from dashboards |
| M3 | Sidebar panel | Implemented. Full management UI |
| M4 | Import action, cutover, retire legacy | Old setup gone |
| M5 | Later: linked-entity chores (due while a sensor is on), calendar entity, assignment and rotation, consumables | |

## Importing from a plain to-do list

A one-time import action reads an existing to-do list and creates a chore per item, keeping each item's done or due state and its completion time. Interval and next-date hints in the item description (`weeks: N, next: <unix ts>`) are parsed when present.

## Open questions

- **Nearest chore time:** an alternative to the fixed tolerance is to pick whichever chore time is closest to the target date. On a regular weekly calendar it gives the same answers as 3 days. It only differs when chore times are irregular, for example every other weekend.
- **Due dates on to-do items:** the to-do entity does not set an item's due date yet. It could carry the end of the current chore time, so the built-in card shows overdue styling.
