# Chore Time

A Home Assistant custom integration for recurring chores.

- **Chore lists** are normal `todo` entities, so the built-in to-do card, Assist, and `todo.*` actions work.
- **Recurrence counts from completion** and snaps to the list's **chore time**, a window read from a calendar (for example every Saturday and Sunday) or from a simple weekly schedule.
- Each list also gets a chore-time binary sensor, a next-chore-time sensor, and an overdue count.

> [!WARNING]
> Early development. The backend works and is driven with actions and the built-in to-do card. The dashboard card and sidebar panel are not built yet. See the [design spec](docs/spec.md) for the model and the milestones.

## Install

The repository is private, and HACS cannot install from a private repository. Copy `custom_components/chore_time` into `/config/custom_components/` on the Home Assistant host, restart, then add **Chore Time** under Settings → Devices & services.

## Quick start

Until the panel exists, lists and chores are created with actions (Developer tools → Actions).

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
- `HA_VERSION=2026.12.4 scripts/develop` runs a specific release and `PORT=8124` moves it off the default port.
- No `sudo` is needed. The script uses Docker when its daemon answers and Podman otherwise (`CONTAINER_RUNTIME` overrides the choice), and adds the SELinux labels the mounts need on Fedora.

## Development

```bash
scripts/setup
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## License

[MIT](LICENSE)
