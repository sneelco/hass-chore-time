// Everything about one chore: what to do with it now, its settings, and its
// history. Also the form for adding a chore. Used by the card and the panel.

import { LitElement, css, html, nothing } from "lit";
import type { PropertyValues } from "lit";
import {
  addChore,
  choreAction,
  choreHistory,
  removeChore,
  updateChore,
  type ChoreSettings,
} from "./api";
import "./dialog";
import { errorMessage } from "./feed";
import { formatFull, formatWhen, recurrenceText, statusText } from "./format";
import { controls } from "./styles";
import type {
  Chore,
  ChoreAction,
  ChoreList,
  HistoryEntry,
  HomeAssistant,
  Recurrence,
  Unit,
} from "./types";

const RECURRENCES: { value: Recurrence; label: string; hint: string }[] = [
  {
    value: "interval",
    label: "Repeats after it's done",
    hint: "Counts from the day you complete it, then waits for chore time.",
  },
  {
    value: "fixed",
    label: "Repeats on a schedule",
    hint: "Keeps to its dates, however late it was done.",
  },
  {
    value: "manual",
    label: "When marked due",
    hint: "Comes due only when you or an automation mark it due.",
  },
  {
    value: "once",
    label: "One-off",
    hint: "Removed a week after it is done.",
  },
];

const HISTORY_LABELS: Record<string, string> = {
  completed: "Completed",
  skipped: "Skipped",
  snoozed: "Snoozed",
  marked_due: "Marked due",
  undone: "Undone",
};

interface Form {
  name: string;
  notes: string;
  recurrence: Recurrence;
  every: number;
  unit: Unit;
  next_due: string;
}

const EMPTY: Form = {
  name: "",
  notes: "",
  recurrence: "interval",
  every: 1,
  unit: "weeks",
  next_due: "",
};

export class ChoreTimeChoreDialog extends LitElement {
  static properties = {
    hass: { attribute: false },
    list: { attribute: false },
    choreId: {},
    open: { type: Boolean },
    canManage: { type: Boolean },
    form: { state: true },
    error: { state: true },
    busy: { state: true },
    confirmDelete: { state: true },
    history: { state: true },
  };

  declare hass: HomeAssistant;
  declare list: ChoreList | undefined;
  /** The chore to show, or null to add one. */
  declare choreId: string | null;
  declare open: boolean;
  declare canManage: boolean;
  declare private form: Form;
  declare private error: string;
  declare private busy: boolean;
  declare private confirmDelete: boolean;
  declare private history: HistoryEntry[] | undefined;

  constructor() {
    super();
    this.choreId = null;
    this.open = false;
    this.canManage = false;
    this.form = { ...EMPTY };
    this.error = "";
    this.busy = false;
    this.confirmDelete = false;
  }

  private get chore(): Chore | undefined {
    return this.list?.chores.find((chore) => chore.id === this.choreId);
  }

  protected willUpdate(changed: PropertyValues): void {
    // Fill the form when the dialog opens, not on every update from the
    // backend, which would wipe what is being typed.
    if ((changed.has("open") || changed.has("choreId")) && this.open) {
      const chore = this.chore;
      this.form = chore
        ? {
            name: chore.name,
            notes: chore.notes,
            recurrence: chore.recurrence,
            every: chore.every,
            unit: chore.unit,
            next_due: chore.target ?? "",
          }
        : { ...EMPTY };
      this.error = "";
      this.confirmDelete = false;
      this.history = undefined;
      if (chore) void this.loadHistory(chore.id);
    }
  }

  private async loadHistory(choreId: string): Promise<void> {
    if (!this.list) return;
    try {
      const history = await choreHistory(this.hass, this.list.id, choreId);
      if (this.choreId === choreId) this.history = history;
    } catch {
      // History is a nicety. The dialog works without it.
    }
  }

  private close(): void {
    this.dispatchEvent(new CustomEvent("closed"));
  }

  private async run(work: () => Promise<unknown>): Promise<void> {
    this.busy = true;
    this.error = "";
    try {
      await work();
      this.close();
    } catch (err) {
      this.error = errorMessage(err);
    } finally {
      this.busy = false;
    }
  }

  private act(action: ChoreAction): void {
    const list = this.list;
    const chore = this.chore;
    if (list && chore) void this.run(() => choreAction(this.hass, list.id, chore.id, action));
  }

  private save(event: Event): void {
    event.preventDefault();
    const list = this.list;
    if (!list) return;
    const form = this.form;
    const chore = this.chore;
    if (!chore) {
      void this.run(() =>
        addChore(this.hass, list.id, {
          name: form.name,
          notes: form.notes,
          recurrence: form.recurrence,
          every: form.every,
          unit: form.unit,
          ...(form.next_due && { next_due: form.next_due }),
        }),
      );
      return;
    }
    // Send only what changed. A date that is sent reschedules the chore, so
    // it must not go along just because it was on the form.
    const changes: Partial<ChoreSettings> = {};
    if (form.name.trim() !== chore.name) changes.name = form.name;
    if (form.notes !== chore.notes) changes.notes = form.notes;
    if (form.recurrence !== chore.recurrence) changes.recurrence = form.recurrence;
    if (form.every !== chore.every) changes.every = form.every;
    if (form.unit !== chore.unit) changes.unit = form.unit;
    if (form.next_due && form.next_due !== chore.target) changes.next_due = form.next_due;
    if (!Object.keys(changes).length) {
      this.close();
      return;
    }
    void this.run(() => updateChore(this.hass, list.id, chore.id, changes));
  }

  private deleteChore(): void {
    const list = this.list;
    const chore = this.chore;
    if (!list || !chore) return;
    if (!this.confirmDelete) {
      this.confirmDelete = true;
      return;
    }
    void this.run(() => removeChore(this.hass, list.id, chore.id));
  }

  private set<K extends keyof Form>(key: K, value: Form[K]): void {
    this.form = { ...this.form, [key]: value };
  }

  protected render() {
    const chore = this.chore;
    const adding = this.choreId === null;
    // The chore can vanish while the dialog is open, deleted from elsewhere.
    const gone = !adding && !chore;
    return html`
      <chore-time-dialog
        .open=${this.open && !gone}
        .heading=${adding ? "Add chore" : (chore?.name ?? "")}
        @closed=${this.close}
      >
        ${chore ? this.renderNow(chore) : nothing}
        ${this.canManage ? this.renderForm(adding) : nothing}
        ${!this.canManage && chore?.notes ? html`<p class="notes">${chore.notes}</p>` : nothing}
        ${this.error ? html`<div class="error" role="alert">${this.error}</div>` : nothing}
        ${chore ? this.renderHistory() : nothing}
        ${this.canManage
          ? html`
              ${chore
                ? html`<button
                    slot="actions"
                    class="button danger ${this.confirmDelete ? "primary" : ""} left"
                    ?disabled=${this.busy}
                    @click=${this.deleteChore}
                  >
                    ${this.confirmDelete ? "Delete for good" : "Delete"}
                  </button>`
                : nothing}
              <button slot="actions" class="button" @click=${this.close}>Cancel</button>
              <button
                slot="actions"
                class="button primary"
                ?disabled=${this.busy || !this.form.name.trim()}
                @click=${this.save}
              >
                ${adding ? "Add" : "Save"}
              </button>
            `
          : html`<button slot="actions" class="button" @click=${this.close}>Close</button>`}
      </chore-time-dialog>
    `;
  }

  private renderNow(chore: Chore) {
    const repeats = chore.recurrence === "interval" || chore.recurrence === "fixed";
    return html`
      <div class="now">
        <div class="facts">
          <span class="badge ${chore.overdue ? "overdue" : chore.status === "due" ? "due" : ""}">
            ${statusText(this.hass, chore)}
          </span>
          <span>${recurrenceText(chore)}</span>
          ${chore.last_completed
            ? html`<span>Last done ${formatWhen(this.hass, chore.last_completed)}</span>`
            : nothing}
        </div>
        <div class="actions">
          ${chore.status === "due"
            ? html`
                <button
                  class="button primary"
                  ?disabled=${this.busy}
                  @click=${() => this.act("complete")}
                >
                  <ha-icon icon="mdi:check"></ha-icon>Done
                </button>
                <button
                  class="button"
                  title="Hide until the next chore time"
                  ?disabled=${this.busy}
                  @click=${() => this.act("snooze")}
                >
                  <ha-icon icon="mdi:sleep"></ha-icon>Snooze
                </button>
                ${repeats
                  ? html`<button
                      class="button"
                      title="Move on by one interval without counting it as done"
                      ?disabled=${this.busy}
                      @click=${() => this.act("skip")}
                    >
                      <ha-icon icon="mdi:skip-next"></ha-icon>Skip
                    </button>`
                  : nothing}
              `
            : html`
                ${chore.can_undo
                  ? html`<button
                      class="button"
                      ?disabled=${this.busy}
                      @click=${() => this.act("undo")}
                    >
                      <ha-icon icon="mdi:undo"></ha-icon>Undo
                    </button>`
                  : nothing}
                <button
                  class="button"
                  ?disabled=${this.busy}
                  @click=${() => this.act("mark_due")}
                >
                  <ha-icon icon="mdi:alert-circle-outline"></ha-icon>Mark due
                </button>
              `}
        </div>
      </div>
    `;
  }

  private renderForm(adding: boolean) {
    const form = this.form;
    const repeats = form.recurrence === "interval" || form.recurrence === "fixed";
    const recurrence = RECURRENCES.find((option) => option.value === form.recurrence);
    // Each select gets its value both ways. The selected option covers the
    // first render, when the property is set before the options exist. The
    // property covers a dialog that is opened again: a select keeps what was
    // last picked by hand, whatever its options say.
    return html`
      <form id="chore" @submit=${this.save}>
        <label class="field">
          Name
          <input
            type="text"
            required
            autocomplete="off"
            .value=${form.name}
            @input=${(e: InputEvent) => this.set("name", (e.target as HTMLInputElement).value)}
          />
        </label>
        <label class="field">
          Repeat
          <select
            .value=${form.recurrence}
            @change=${(e: Event) =>
              this.set("recurrence", (e.target as HTMLSelectElement).value as Recurrence)}
          >
            ${RECURRENCES.map(
              (option) =>
                html`<option value=${option.value} ?selected=${option.value === form.recurrence}>
                  ${option.label}
                </option>`,
            )}
          </select>
          <span class="hint">${recurrence?.hint}</span>
        </label>
        ${repeats
          ? html`<div class="pair">
              <label class="field">
                Every
                <input
                  type="number"
                  min="1"
                  max="999"
                  required
                  .value=${String(form.every)}
                  @input=${(e: InputEvent) =>
                    this.set(
                      "every",
                      Math.max(1, Math.round(Number((e.target as HTMLInputElement).value)) || 1),
                    )}
                />
              </label>
              <label class="field">
                Unit
                <select
                  .value=${form.unit}
                  @change=${(e: Event) =>
                    this.set("unit", (e.target as HTMLSelectElement).value as Unit)}
                >
                  ${(["days", "weeks", "months"] as const).map(
                    (unit) =>
                      html`<option value=${unit} ?selected=${unit === form.unit}>${unit}</option>`,
                  )}
                </select>
              </label>
            </div>`
          : nothing}
        ${form.recurrence !== "manual"
          ? html`<label class="field">
              ${adding ? "First due" : "Next due"}
              <input
                type="date"
                .value=${form.next_due}
                @input=${(e: InputEvent) =>
                  this.set("next_due", (e.target as HTMLInputElement).value)}
              />
              <span class="hint">
                ${adding
                  ? "Leave empty to make it due now."
                  : "Change the date to reschedule."}
                It shows up at the chore time for that date.
              </span>
            </label>`
          : nothing}
        <label class="field">
          Notes
          <textarea
            .value=${form.notes}
            @input=${(e: InputEvent) => this.set("notes", (e.target as HTMLTextAreaElement).value)}
          ></textarea>
        </label>
      </form>
    `;
  }

  private renderHistory() {
    if (!this.history?.length) return nothing;
    return html`
      <details>
        <summary>History</summary>
        <ul>
          ${this.history.map(
            (entry) =>
              html`<li>
                <span>${HISTORY_LABELS[entry.action] ?? entry.action}</span>
                <span class="hint">${formatFull(this.hass, entry.at)}</span>
              </li>`,
          )}
        </ul>
      </details>
    `;
  }

  static styles = [
    controls,
    css`
      .now {
        display: flex;
        flex-direction: column;
        gap: 12px;
        padding-bottom: 16px;
      }
      .facts {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 6px 12px;
        font-size: 14px;
        color: var(--secondary-text-color);
      }
      .actions {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
      }
      form {
        display: flex;
        flex-direction: column;
        gap: 14px;
        padding-top: 4px;
      }
      .now + form {
        padding-top: 16px;
        border-top: 1px solid var(--divider-color);
      }
      .pair {
        display: grid;
        grid-template-columns: 1fr 2fr;
        gap: 12px;
      }
      .notes {
        margin: 0 0 12px;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }
      .error {
        margin-top: 14px;
      }
      details {
        margin-top: 16px;
        font-size: 14px;
      }
      summary {
        cursor: pointer;
        color: var(--secondary-text-color);
      }
      ul {
        margin: 8px 0 0;
        padding: 0;
        list-style: none;
      }
      li {
        display: flex;
        justify-content: space-between;
        gap: 12px;
        padding: 4px 0;
      }
      .left {
        margin-right: auto;
      }
    `,
  ];
}

if (!customElements.get("chore-time-chore-dialog")) {
  customElements.define("chore-time-chore-dialog", ChoreTimeChoreDialog);
}
