# Chore Time

A Home Assistant custom integration for recurring chores.

- **Chore lists** are normal `todo` entities, so the built-in to-do card, Assist, and `todo.*` actions work.
- **Recurrence counts from completion** and snaps to the list's **chore time**, a window read from a calendar (for example every Saturday and Sunday) or from a simple weekly schedule.
- Each list also gets a chore-time binary sensor, a next-chore-time sensor, and an overdue count.
- A **dashboard card** shows what is due, and a **Chores panel** in the sidebar manages the lists and chores.

![The Chores panel, listing the chores of a list with their state, repeat, last done and next due dates](docs/images/panel.png)

> [!WARNING]
> Early development. See the [design spec](docs/spec.md) for the model and the milestones.

## Install

The integration installs from the Marketplace in Home Assistant, which needs a connected GitHub account to add a repository like this one.

[![Open your Home Assistant instance and open Chore Time in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=sneelco&repository=hass-chore-time&category=integration)

1. Select the button above, and follow the link to your Home Assistant.
2. Download Chore Time from the page that opens, and restart Home Assistant if it asks.
3. Add **Chore Time** under Settings → Devices & services, or with this button:

   [![Open your Home Assistant instance and start setting up Chore Time.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=chore_time)

The first button needs Home Assistant 2026.11 or newer. If a button opens your default dashboard instead, the [`my` integration](https://www.home-assistant.io/integrations/my/) is not loaded. It is part of `default_config`. Without that, add `my:` to `configuration.yaml` and restart.

To add it without the button:

1. Go to **Settings** → **Marketplace** and select **Add from link**.
2. Enter `sneelco/hass-chore-time`, and choose the integration type if it asks.
3. Open Chore Time, download it, and restart Home Assistant if it asks. Then add **Chore Time** under Settings → Devices & services.

To install by hand, download `chore_time.zip` from the [latest release](https://github.com/sneelco/hass-chore-time/releases/latest), unpack it into `/config/custom_components/chore_time/`, restart Home Assistant and add **Chore Time** under Settings → Devices & services.

The card and the panel are built rather than committed, so a copy of `custom_components/chore_time` taken straight from the repository lacks them. It still works, with actions and the built-in to-do card only, and Home Assistant's log says so at startup. Run `scripts/build-frontend` first to get them.

## Chores panel

Administrators get a **Chores** entry in the sidebar. It is where lists and chores are managed:

- Create, rename and delete lists, and set each list's chore time: calendar events, the same days every week, or none.
- Add, edit and delete chores, with their repeat, next date and notes.
- See every chore's state, when it was last done and when it is next due. Search, filter and sort.
- Complete, snooze, skip, undo or mark a chore due, and see its history.

<p>
  <img src="docs/images/list-settings.png" width="49%" align="top" alt="List settings, with the chore time read from a calendar">
  <img src="docs/images/chore-dialog.png" width="49%" align="top" alt="A chore's dialog, with its actions and its settings">
</p>

## Dashboard card

The card shows what is due. Tap a chore to tick it off, with a few seconds to undo. The menu on each row has snooze, skip and, for administrators, the chore's settings. It follows the dashboard's theme.

<p>
  <img src="docs/images/card.png" width="49%" alt="The card, with due, done and upcoming chores">
  <img src="docs/images/card-dark.png" width="49%" alt="The same card in a dark theme">
</p>

Add it from the card picker ("Chore Time"), or in YAML:

```yaml
type: custom:chore-time-card
lists:
  - todo.weekend_chores
show_upcoming: true
```

| Option | Default | |
| --- | --- | --- |
| `lists` | every list | To-do entities of the lists to show. List names work too |
| `title` | the list's name | Heading |
| `show_upcoming` | `false` | Also list the next five chores that are not due yet |
| `show_done` | `false` | Also list what was done in the last day or during this chore time |
| `only_during_chore_time` | `false` | Hide the chores outside chore time |
| `allow_manage` | `true` | Let administrators add and edit chores from the card. Turn off for a wall tablet |

The card picker's editor has the same options, with a live preview:

![The card's visual editor next to a preview of the card](docs/images/card-editor.png)

The integration loads the card by itself. There is no dashboard resource to add.

## Actions

Everything the panel does is also an action (Developer tools → Actions), for scripts and automations.

Create a list whose chore time comes from calendar events named "Chore Time", with chores showing one day early:

```yaml
action: chore_time.create_list
data:
  name: Weekend Chores
  window_source: calendar
  calendar: calendar.chores
  event_name: Chore Time
  lead_days: 1
```

Add chores to it:

```yaml
action: chore_time.add_chore
target:
  entity_id: todo.weekend_chores
data:
  name: Mow Lawn
  recurrence: interval
  every: 2
  unit: weeks
```

Then check chores off in any to-do card that shows `todo.weekend_chores`, or with `chore_time.complete_chore`. `chore_time.get_chores` returns every chore with its state and next due time.

| Recurrence | Comes due |
| --- | --- |
| `interval` | Some time after it was last completed |
| `fixed` | On a fixed schedule, however late it was completed |
| `manual` | Only when marked due, by `chore_time.mark_due` or by unchecking it |
| `once` | Never again. Removed a week after completion |

## Try it in a throwaway Home Assistant

With Docker or Podman installed:

```bash
scripts/develop
```

This starts the current stable Home Assistant in a container at <http://localhost:8123> with the integration mounted from the working tree. Create an account, add **Chore Time** under Settings → Devices & services, then create a list. A weekly schedule needs no calendar:

```yaml
action: chore_time.create_list
data:
  name: Weekend Chores
  window_source: weekly
  weekdays: [sat, sun]
  start_time: "07:00:00"
  end_time: "18:00:00"
  lead_days: 1
```

To test a calendar-driven list, add the **Local calendar** integration and create events in it.

- Configuration is kept in `.ha/`, which git ignores, so the instance survives restarts. `scripts/develop reset` wipes it.
- After changing Python code, restart Home Assistant (Ctrl-C and run the script again, or Developer tools → Restart).
- The script builds the card and the panel when their sources changed. After a change under `frontend/` while it is running, run `scripts/build-frontend`, restart Home Assistant and reload the browser.
- `HA_VERSION=2026.12.4 scripts/develop` runs a specific release and `PORT=8124` moves it off the default port.
- No `sudo` is needed. The script uses Docker when its daemon answers and Podman otherwise (`CONTAINER_RUNTIME` overrides the choice), and adds the SELinux labels the mounts need on Fedora.

## Development

```bash
scripts/setup
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The card and the panel are TypeScript and Lit under `frontend/`, bundled by Vite into `custom_components/chore_time/frontend/chore-time.js`, which git ignores.

```bash
scripts/build-frontend          # type-check and bundle
cd frontend && npm run typecheck
```

To release, publish a release on GitHub with a new tag such as `v0.3.0`, or push the tag:

```bash
git tag v0.3.0 && git push origin v0.3.0
```

The Release workflow builds `chore_time.zip` with `scripts/package` and attaches it to the release, creating the release if the tag was pushed. The version comes from the tag. `manifest.json` in the repository stays at `0.0.0`, so there is nothing to bump first.

## License

[MIT](LICENSE)
