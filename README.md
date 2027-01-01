# Chore Time

A Home Assistant custom integration for recurring chores.

- **Chore lists** are normal `todo` entities, so the built-in to-do card, Assist, and `todo.*` actions work.
- **Recurrence counts from completion** and snaps to the list's **chore time**, a window read from a calendar (for example every Saturday and Sunday).
- A **dashboard card** and a **sidebar panel** for managing lists and chores.

> [!WARNING]
> Early development. The integration installs and loads but does nothing yet. See the [design spec](docs/spec.md) for what is being built and the milestones.

## Install

With HACS: add this repository as a custom repository of type *Integration*, install **Chore Time**, restart Home Assistant, then add the integration under Settings → Devices & services.

## Development

```bash
scripts/setup
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```
