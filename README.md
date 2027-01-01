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

## Development

```bash
scripts/setup
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## License

[MIT](LICENSE)
