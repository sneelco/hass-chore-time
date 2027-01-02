// Create a chore list or change its settings.

import { LitElement, css, html, nothing } from "lit";
import type { PropertyValues } from "lit";
import { createList, deleteList, updateList } from "./api";
import "./dialog";
import { errorMessage } from "./feed";
import { weekdayName } from "./format";
import { controls } from "./styles";
import type { ChoreList, HomeAssistant, ListSettings, Weekday, WindowSource } from "./types";
import { WEEKDAYS } from "./types";

const SOURCES: { value: WindowSource; label: string; hint: string }[] = [
  {
    value: "calendar",
    label: "Calendar events",
    hint: "Chore time is whenever a matching event is on the calendar.",
  },
  {
    value: "weekly",
    label: "The same days every week",
    hint: "Chore time is the same days and hours each week.",
  },
  {
    value: "none",
    label: "No chore time",
    hint: "Chores come due on their day, whatever day that is.",
  },
];

const DEFAULTS: ListSettings = {
  name: "",
  window_source: "weekly",
  calendar: null,
  event_name: "",
  weekdays: ["sat", "sun"],
  start_time: "08:00:00",
  end_time: "18:00:00",
  group_consecutive_days: true,
  early_tolerance_days: 3,
  lead_days: 0,
};

export class ChoreTimeListDialog extends LitElement {
  static properties = {
    hass: { attribute: false },
    list: { attribute: false },
    open: { type: Boolean },
    form: { state: true },
    error: { state: true },
    busy: { state: true },
    confirmDelete: { state: true },
  };

  declare hass: HomeAssistant;
  /** The list to change, or undefined to create one. */
  declare list: ChoreList | undefined;
  declare open: boolean;
  declare private form: ListSettings;
  declare private error: string;
  declare private busy: boolean;
  declare private confirmDelete: boolean;

  constructor() {
    super();
    this.open = false;
    this.form = { ...DEFAULTS };
    this.error = "";
    this.busy = false;
    this.confirmDelete = false;
  }

  protected willUpdate(changed: PropertyValues): void {
    if (changed.has("open") && this.open) {
      const list = this.list;
      this.form = list
        ? {
            name: list.name,
            window_source: list.window_source,
            calendar: list.calendar,
            event_name: list.event_name,
            weekdays: [...list.weekdays],
            start_time: list.start_time,
            end_time: list.end_time,
            group_consecutive_days: list.group_consecutive_days,
            early_tolerance_days: list.early_tolerance_days,
            lead_days: list.lead_days,
          }
        : { ...DEFAULTS, weekdays: [...DEFAULTS.weekdays] };
      this.error = "";
      this.confirmDelete = false;
    }
  }

  private get calendars(): { id: string; name: string }[] {
    return Object.keys(this.hass.states)
      .filter((id) => id.startsWith("calendar."))
      .map((id) => ({ id, name: this.hass.states[id]?.attributes.friendly_name ?? id }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  private close(detail: { listId?: string } = {}): void {
    this.dispatchEvent(new CustomEvent("closed", { detail }));
  }

  private set<K extends keyof ListSettings>(key: K, value: ListSettings[K]): void {
    this.form = { ...this.form, [key]: value };
  }

  private toggleDay(day: Weekday): void {
    const days = new Set(this.form.weekdays);
    if (days.has(day)) days.delete(day);
    else days.add(day);
    this.set(
      "weekdays",
      WEEKDAYS.filter((weekday) => days.has(weekday)),
    );
  }

  private get problem(): string {
    const form = this.form;
    if (!form.name.trim()) return "Give the list a name.";
    if (form.window_source === "weekly" && !form.weekdays.length) return "Pick at least one day.";
    if (form.window_source === "calendar" && !form.calendar) return "Pick a calendar.";
    return "";
  }

  private async save(event: Event): Promise<void> {
    event.preventDefault();
    if (this.problem || this.busy) return;
    const form = this.form;
    // Send only what belongs to the chosen source. The rest keeps its value.
    const settings: Partial<ListSettings> = {
      name: form.name,
      window_source: form.window_source,
      early_tolerance_days: form.early_tolerance_days,
      lead_days: form.lead_days,
    };
    if (form.window_source === "weekly") {
      settings.weekdays = form.weekdays;
      settings.start_time = form.start_time;
      settings.end_time = form.end_time;
    } else if (form.window_source === "calendar") {
      settings.calendar = form.calendar;
      settings.event_name = form.event_name.trim();
      settings.group_consecutive_days = form.group_consecutive_days;
    }
    this.busy = true;
    this.error = "";
    try {
      if (this.list) {
        await updateList(this.hass, this.list.id, settings);
        this.close();
      } else {
        const created = await createList(this.hass, settings);
        this.close({ listId: created.list_id });
      }
    } catch (err) {
      this.error = errorMessage(err);
    } finally {
      this.busy = false;
    }
  }

  private async deleteThisList(): Promise<void> {
    if (!this.list) return;
    if (!this.confirmDelete) {
      this.confirmDelete = true;
      return;
    }
    this.busy = true;
    this.error = "";
    try {
      await deleteList(this.hass, this.list.id);
      this.close();
    } catch (err) {
      this.error = errorMessage(err);
    } finally {
      this.busy = false;
    }
  }

  protected render() {
    const form = this.form;
    const list = this.list;
    const source = SOURCES.find((option) => option.value === form.window_source);
    const count = list?.chores.length ?? 0;
    return html`
      <chore-time-dialog
        .open=${this.open}
        .heading=${list ? "List settings" : "New chore list"}
        @closed=${() => this.close()}
      >
        <form @submit=${this.save}>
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
            Chore time
            <!-- The value is set as a property too: see the chore dialog. -->
            <select
              .value=${form.window_source}
              @change=${(e: Event) =>
                this.set("window_source", (e.target as HTMLSelectElement).value as WindowSource)}
            >
              ${SOURCES.map(
                (option) =>
                  html`<option
                    value=${option.value}
                    ?selected=${option.value === form.window_source}
                  >
                    ${option.label}
                  </option>`,
              )}
            </select>
            <span class="hint">${source?.hint}</span>
          </label>

          ${form.window_source === "weekly" ? this.renderWeekly() : nothing}
          ${form.window_source === "calendar" ? this.renderCalendar() : nothing}
          ${form.window_source !== "none"
            ? html`
                <label class="field">
                  Show chores this many days before chore time
                  <input
                    type="number"
                    min="0"
                    max="6"
                    .value=${String(form.lead_days)}
                    @input=${(e: InputEvent) =>
                      this.set("lead_days", clamp((e.target as HTMLInputElement).value, 0, 6))}
                  />
                  <span class="hint">
                    0 shows them when chore time starts. 1 shows weekend chores on Friday.
                  </span>
                </label>
                <label class="field">
                  Bring chores forward by up to this many days
                  <input
                    type="number"
                    min="0"
                    max="30"
                    .value=${String(form.early_tolerance_days)}
                    @input=${(e: InputEvent) =>
                      this.set(
                        "early_tolerance_days",
                        clamp((e.target as HTMLInputElement).value, 0, 30),
                      )}
                  />
                  <span class="hint">
                    A chore whose date falls up to this many days after a chore time comes due in
                    that chore time, not the next one. With 3, a two-week chore done on a Monday is
                    back on the second weekend, not the third.
                  </span>
                </label>
              `
            : nothing}
          ${this.error ? html`<div class="error" role="alert">${this.error}</div>` : nothing}
          ${this.confirmDelete
            ? html`<div class="warning">
                This deletes the list${count
                  ? ` and its ${count} chore${count === 1 ? "" : "s"}`
                  : ""},
                with its history and entities.
              </div>`
            : nothing}
        </form>

        ${list
          ? html`<button
              slot="actions"
              class="button danger ${this.confirmDelete ? "primary" : ""} left"
              ?disabled=${this.busy}
              @click=${this.deleteThisList}
            >
              ${this.confirmDelete ? "Delete for good" : "Delete list"}
            </button>`
          : nothing}
        <button slot="actions" class="button" @click=${() => this.close()}>Cancel</button>
        <button
          slot="actions"
          class="button primary"
          title=${this.problem}
          ?disabled=${this.busy || Boolean(this.problem)}
          @click=${this.save}
        >
          ${list ? "Save" : "Create"}
        </button>
      </chore-time-dialog>
    `;
  }

  private renderWeekly() {
    const form = this.form;
    return html`
      <div class="field">
        <span>Days</span>
        <div class="days" role="group" aria-label="Days">
          ${WEEKDAYS.map(
            (day) =>
              html`<button
                type="button"
                class="day ${form.weekdays.includes(day) ? "on" : ""}"
                aria-pressed=${form.weekdays.includes(day)}
                title=${weekdayName(this.hass, day, "long")}
                @click=${() => this.toggleDay(day)}
              >
                ${weekdayName(this.hass, day)}
              </button>`,
          )}
        </div>
      </div>
      <div class="pair">
        <label class="field">
          From
          <input
            type="time"
            .value=${form.start_time.slice(0, 5)}
            @input=${(e: InputEvent) =>
              this.set("start_time", `${(e.target as HTMLInputElement).value || "00:00"}:00`)}
          />
        </label>
        <label class="field">
          Until
          <input
            type="time"
            .value=${form.end_time.slice(0, 5)}
            @input=${(e: InputEvent) =>
              this.set("end_time", `${(e.target as HTMLInputElement).value || "00:00"}:00`)}
          />
        </label>
      </div>
      <span class="hint">The same time in both means the whole day.</span>
    `;
  }

  private renderCalendar() {
    const form = this.form;
    const calendars = this.calendars;
    return html`
      <label class="field">
        Calendar
        <select
          .value=${form.calendar ?? ""}
          @change=${(e: Event) =>
            this.set("calendar", (e.target as HTMLSelectElement).value || null)}
        >
          <option value="" ?selected=${!form.calendar}>Pick a calendar</option>
          ${calendars.map(
            (calendar) =>
              html`<option value=${calendar.id} ?selected=${calendar.id === form.calendar}>
                ${calendar.name}
              </option>`,
          )}
          ${form.calendar && !calendars.some((calendar) => calendar.id === form.calendar)
            ? html`<option value=${form.calendar} selected>${form.calendar} (missing)</option>`
            : nothing}
        </select>
        ${calendars.length
          ? nothing
          : html`<span class="hint">
              Home Assistant has no calendars yet. Add one first, for example with the Local
              calendar integration.
            </span>`}
      </label>
      <label class="field">
        Event name
        <input
          type="text"
          autocomplete="off"
          placeholder="Any event"
          .value=${form.event_name}
          @input=${(e: InputEvent) => this.set("event_name", (e.target as HTMLInputElement).value)}
        />
        <span class="hint">Only events with exactly this name count. Empty means every event.</span>
      </label>
      <label class="check">
        <input
          type="checkbox"
          .checked=${form.group_consecutive_days}
          @change=${(e: Event) =>
            this.set("group_consecutive_days", (e.target as HTMLInputElement).checked)}
        />
        Treat events on consecutive days as one chore time
      </label>
    `;
  }

  static styles = [
    controls,
    css`
      form {
        display: flex;
        flex-direction: column;
        gap: 14px;
        padding-top: 4px;
      }
      .field {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 13px;
        color: var(--secondary-text-color);
      }
      .pair {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 12px;
      }
      .days {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
      }
      .day {
        min-width: 44px;
        min-height: 36px;
        padding: 0 10px;
        border: 1px solid var(--divider-color);
        border-radius: 18px;
        background: transparent;
        color: var(--primary-text-color);
        font-size: 14px;
      }
      .day.on {
        border-color: var(--primary-color);
        background: var(--primary-color);
        color: var(--text-primary-color, #fff);
      }
      .left {
        margin-right: auto;
      }
    `,
  ];
}

function clamp(value: string, min: number, max: number): number {
  const number = Math.round(Number(value));
  return Number.isFinite(number) ? Math.min(max, Math.max(min, number)) : min;
}

if (!customElements.get("chore-time-list-dialog")) {
  customElements.define("chore-time-list-dialog", ChoreTimeListDialog);
}
