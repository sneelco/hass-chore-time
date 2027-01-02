// The sidebar panel: every list and every chore, with all their settings.

import { LitElement, css, html, nothing } from "lit";
import type { PropertyValues } from "lit";
import { choreAction, skipWindow } from "./api";
import { hassMatters } from "./card";
import "./chore-dialog";
import { errorMessage, follow, isOutdated, type FeedState } from "./feed";
import {
  dueChores,
  formatWhen,
  overdueCount,
  recurrenceText,
  statusText,
  windowStatus,
  windowText,
} from "./format";
import "./list-dialog";
import { controls } from "./styles";
import type { Chore, ChoreList, HomeAssistant } from "./types";

type SortKey = "order" | "name" | "status" | "last_completed" | "next_due";
type Filter = "all" | "due" | "later";

const SELECTED_KEY = "chore-time-selected-list";

// A column without a key cannot be sorted by.
const COLUMNS: { key?: Exclude<SortKey, "order">; label: string; wide?: boolean }[] = [
  { key: "name", label: "Chore" },
  { key: "status", label: "State" },
  { label: "Repeats", wide: true },
  { key: "last_completed", label: "Last done", wide: true },
  { key: "next_due", label: "Next due" },
];

/** Due chores first, overdue ones ahead of those, then by when they return. */
function statusRank(chore: Chore): number {
  if (chore.status === "due") return chore.overdue ? 0 : 1;
  return chore.status === "snoozed" ? 2 : 3;
}

export class ChoreTimePanel extends LitElement {
  static properties = {
    hass: { attribute: false },
    narrow: { type: Boolean, reflect: true },
    feed: { state: true },
    selected: { state: true },
    search: { state: true },
    filter: { state: true },
    sort: { state: true },
    choreDialog: { state: true },
    listDialog: { state: true },
    error: { state: true },
  };

  declare hass: HomeAssistant | undefined;
  declare narrow: boolean;
  declare private feed: FeedState;
  declare private selected: string | null;
  declare private search: string;
  declare private filter: Filter;
  declare private sort: { key: SortKey; descending: boolean };
  declare private choreDialog: { choreId: string | null } | null;
  /** "new" to create a list, "edit" to change the selected one. */
  declare private listDialog: "new" | "edit" | null;
  declare private error: string;
  private unfollow?: () => void;

  constructor() {
    super();
    this.narrow = false;
    this.feed = {};
    this.selected = localStorage.getItem(SELECTED_KEY);
    this.search = "";
    this.filter = "all";
    this.sort = { key: "order", descending: false };
    this.choreDialog = null;
    this.listDialog = null;
    this.error = "";
  }

  connectedCallback(): void {
    super.connectedCallback();
    this.startFollowing();
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    this.unfollow?.();
    this.unfollow = undefined;
  }

  protected shouldUpdate(changed: PropertyValues): boolean {
    return (
      changed.size > 1 ||
      !changed.has("hass") ||
      // The list dialog offers the calendars that exist right now.
      this.listDialog !== null ||
      hassMatters(changed.get("hass") as HomeAssistant | undefined, this.hass)
    );
  }

  protected willUpdate(): void {
    this.startFollowing();
  }

  private startFollowing(): void {
    if (!this.unfollow && this.hass && this.isConnected) {
      this.unfollow = follow(this.hass, (state) => {
        this.feed = state;
      });
    }
  }

  private get lists(): ChoreList[] {
    return this.feed.snapshot?.lists ?? [];
  }

  private get list(): ChoreList | undefined {
    return this.lists.find((list) => list.id === this.selected) ?? this.lists[0];
  }

  private select(listId: string): void {
    this.selected = listId;
    this.search = "";
    this.filter = "all";
    localStorage.setItem(SELECTED_KEY, listId);
  }

  private toggleMenu(): void {
    this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
  }

  private async run(work: () => Promise<unknown>): Promise<void> {
    this.error = "";
    try {
      await work();
    } catch (err) {
      this.error = errorMessage(err);
    }
  }

  /** Ascending, then descending, then back to the order of the list. */
  private sortBy(key: SortKey): void {
    if (this.sort.key !== key) this.sort = { key, descending: false };
    else if (!this.sort.descending) this.sort = { key, descending: true };
    else this.sort = { key: "order", descending: false };
  }

  private visibleChores(list: ChoreList): Chore[] {
    const search = this.search.trim().toLowerCase();
    const chores = list.chores.filter(
      (chore) =>
        (this.filter === "all" || (this.filter === "due") === (chore.status === "due")) &&
        (!search ||
          chore.name.toLowerCase().includes(search) ||
          chore.notes.toLowerCase().includes(search)),
    );
    const { key, descending } = this.sort;
    if (key === "order") return chores;

    const compare = (a: Chore, b: Chore): number => {
      if (key === "name") return a.name.localeCompare(b.name);
      if (key === "status") {
        return (
          statusRank(a) - statusRank(b) || (a.next_due ?? "").localeCompare(b.next_due ?? "")
        );
      }
      // Dates. Chores without one go last, whichever way the column is sorted.
      const left = a[key];
      const right = b[key];
      if (!left || !right) return left ? -1 : right ? 1 : 0;
      return descending ? right.localeCompare(left) : left.localeCompare(right);
    };
    const sorted = [...chores].sort(compare);
    return descending && (key === "name" || key === "status") ? sorted.reverse() : sorted;
  }

  // ----- rendering -----

  protected render() {
    if (!this.hass) return nothing;
    const snapshot = this.feed.snapshot;
    const list = this.list;
    const showMenu = this.narrow || this.hass.dockedSidebar === "always_hidden";

    let body;
    if (!snapshot) {
      body = html`<div class="blank">
        ${this.feed.error ? "Chore Time is not available." : "Loading…"}
      </div>`;
    } else if (!snapshot.loaded) {
      body = html`<div class="blank">Chore Time is not running.</div>`;
    } else if (!list) {
      body = html`<div class="blank">
        <ha-icon icon="mdi:broom"></ha-icon>
        <h2>No chore lists yet</h2>
        <p>
          A list is a set of chores that share one chore time, such as weekend chores or daily
          chores.
        </p>
        <button class="button primary" @click=${() => (this.listDialog = "new")}>
          <ha-icon icon="mdi:plus"></ha-icon>Create a list
        </button>
      </div>`;
    } else {
      body = html`${this.renderTabs(list)}${this.renderList(list)}`;
    }

    return html`
      <header class="toolbar">
        ${showMenu
          ? html`<button class="icon-button" aria-label="Menu" @click=${this.toggleMenu}>
              <ha-icon icon="mdi:menu"></ha-icon>
            </button>`
          : nothing}
        <h1>Chores</h1>
      </header>
      <main>
        ${isOutdated(snapshot)
          ? html`<div class="warning">
              Chore Time was updated.
              <button class="button" @click=${() => location.reload()}>Reload</button>
            </div>`
          : nothing}
        ${this.error
          ? html`<div class="error" role="alert" @click=${() => (this.error = "")}>
              ${this.error}
            </div>`
          : nothing}
        ${body}
      </main>
      <chore-time-chore-dialog
        .hass=${this.hass}
        .list=${list}
        .choreId=${this.choreDialog?.choreId ?? null}
        .open=${Boolean(this.choreDialog && list)}
        .canManage=${true}
        @closed=${() => (this.choreDialog = null)}
      ></chore-time-chore-dialog>
      <chore-time-list-dialog
        .hass=${this.hass}
        .list=${this.listDialog === "edit" ? list : undefined}
        .open=${this.listDialog !== null}
        @closed=${(event: CustomEvent<{ listId?: string }>) => {
          this.listDialog = null;
          if (event.detail.listId) this.select(event.detail.listId);
        }}
      ></chore-time-list-dialog>
    `;
  }

  private renderTabs(current: ChoreList) {
    return html`
      <nav class="tabs" aria-label="Chore lists">
        ${this.lists.map((list) => {
          const due = dueChores(list).length;
          return html`<button
            class="tab ${list.id === current.id ? "on" : ""}"
            aria-current=${list.id === current.id ? "page" : "false"}
            @click=${() => this.select(list.id)}
          >
            ${list.name}
            ${due
              ? html`<span class="badge ${overdueCount(list) ? "overdue" : "due"}">${due}</span>`
              : nothing}
          </button>`;
        })}
        <button class="tab add" @click=${() => (this.listDialog = "new")}>
          <ha-icon icon="mdi:plus"></ha-icon>New list
        </button>
      </nav>
    `;
  }

  private renderList(list: ChoreList) {
    const hass = this.hass!;
    const chores = this.visibleChores(list);
    const due = dueChores(list).length;
    const status = windowStatus(hass, list);
    return html`
      <section class="summary">
        <div class="about">
          <h2>${list.name}</h2>
          <div class="line">
            <ha-icon icon="mdi:calendar-clock"></ha-icon>${windowText(hass, list)}
          </div>
          ${status ? html`<div class="line strong">${status}</div>` : nothing}
        </div>
        <div class="buttons">
          <button class="button primary" @click=${() => (this.choreDialog = { choreId: null })}>
            <ha-icon icon="mdi:plus"></ha-icon>Add chore
          </button>
          ${due && list.window_source !== "none"
            ? html`<button
                class="button"
                title="Snooze everything that is due until the next chore time"
                @click=${() => this.run(() => skipWindow(hass, list.id))}
              >
                <ha-icon icon="mdi:sleep"></ha-icon>Skip this chore time
              </button>`
            : nothing}
          <button class="button" @click=${() => (this.listDialog = "edit")}>
            <ha-icon icon="mdi:cog-outline"></ha-icon>Settings
          </button>
        </div>
      </section>
      ${list.source_ok
        ? nothing
        : html`<div class="warning">
            <ha-icon icon="mdi:calendar-alert"></ha-icon>
            ${list.calendar ?? "The calendar"} can't be read. Until it can, chores come due on
            their date instead of at chore time.
          </div>`}
      ${list.chores.length
        ? html`
            <div class="filters">
              <input
                type="search"
                placeholder="Search chores"
                aria-label="Search chores"
                .value=${this.search}
                @input=${(e: InputEvent) => (this.search = (e.target as HTMLInputElement).value)}
              />
              <div class="segments" role="group" aria-label="Show">
                ${(
                  [
                    ["all", `All ${list.chores.length}`],
                    ["due", `Due ${due}`],
                    ["later", `Not due ${list.chores.length - due}`],
                  ] as const
                ).map(
                  ([value, label]) =>
                    html`<button
                      class=${this.filter === value ? "on" : ""}
                      aria-pressed=${this.filter === value}
                      @click=${() => (this.filter = value)}
                    >
                      ${label}
                    </button>`,
                )}
              </div>
            </div>
            ${chores.length
              ? this.renderTable(list, chores)
              : html`<div class="blank small">No chores match.</div>`}
          `
        : html`<div class="blank small">
            <p>This list has no chores yet.</p>
          </div>`}
    `;
  }

  private renderTable(list: ChoreList, chores: Chore[]) {
    const hass = this.hass!;
    const { key, descending } = this.sort;
    return html`
      <div class="table">
        <table>
          <thead>
            <tr>
              <th class="tick"></th>
              ${COLUMNS.map((column) => {
                const sortKey = column.key;
                if (!sortKey) return html`<th class="plain wide">${column.label}</th>`;
                const sorted = key === sortKey;
                return html`<th
                  class=${column.wide ? "wide" : ""}
                  aria-sort=${sorted ? (descending ? "descending" : "ascending") : "none"}
                >
                  <button
                    title="Sort by ${column.label.toLowerCase()}"
                    @click=${() => this.sortBy(sortKey)}
                  >
                    ${column.label}
                    ${sorted
                      ? html`<ha-icon
                          icon=${descending ? "mdi:arrow-down" : "mdi:arrow-up"}
                        ></ha-icon>`
                      : nothing}
                  </button>
                </th>`;
              })}
            </tr>
          </thead>
          <tbody>
            ${chores.map(
              (chore) => html`
                <tr @click=${() => (this.choreDialog = { choreId: chore.id })}>
                  <td class="tick">
                    ${chore.status === "due"
                      ? html`<button
                          class="icon-button"
                          aria-label="Mark ${chore.name} done"
                          title="Mark done"
                          @click=${(event: Event) => {
                            event.stopPropagation();
                            void this.run(() => choreAction(hass, list.id, chore.id, "complete"));
                          }}
                        >
                          <ha-icon icon="mdi:checkbox-blank-circle-outline"></ha-icon>
                        </button>`
                      : html`<ha-icon
                          class="done"
                          icon=${chore.status === "snoozed" ? "mdi:sleep" : "mdi:check-circle"}
                        ></ha-icon>`}
                  </td>
                  <td>
                    <button class="name" aria-label="Open ${chore.name}">${chore.name}</button>
                    ${chore.notes ? html`<div class="notes">${chore.notes}</div>` : nothing}
                  </td>
                  <td>
                    <span
                      class="badge ${chore.overdue
                        ? "overdue"
                        : chore.status === "due"
                          ? "due"
                          : ""}"
                    >
                      ${chore.status === "due"
                        ? chore.overdue
                          ? chore.missed > 1
                            ? `Overdue ×${chore.missed}`
                            : "Overdue"
                          : "Due"
                        : chore.status === "snoozed"
                          ? "Snoozed"
                          : chore.last_completed
                            ? "Done"
                            : "Not due"}
                    </span>
                  </td>
                  <td class="wide">${recurrenceText(chore)}</td>
                  <td class="wide">
                    ${chore.last_completed ? formatWhen(hass, chore.last_completed) : "Never"}
                  </td>
                  <td>
                    ${chore.status === "due"
                      ? "Now"
                      : chore.next_due
                        ? formatWhen(hass, chore.next_due)
                        : html`<span class="muted" title=${statusText(hass, chore)}>–</span>`}
                  </td>
                </tr>
              `,
            )}
          </tbody>
        </table>
      </div>
    `;
  }

  static styles = [
    controls,
    css`
      :host {
        display: block;
        min-height: 100vh;
        background: var(--primary-background-color);
        color: var(--primary-text-color);
        font-family: var(--ha-font-family-body, Roboto, sans-serif);
      }
      .toolbar {
        position: sticky;
        top: 0;
        z-index: 2;
        display: flex;
        align-items: center;
        gap: 4px;
        box-sizing: border-box;
        height: var(--header-height, 56px);
        padding: 0 12px;
        border-bottom: 1px solid var(--divider-color);
        background: var(--app-header-background-color, var(--primary-color));
        color: var(--app-header-text-color, #fff);
      }
      .toolbar .icon-button {
        color: inherit;
      }
      h1 {
        margin: 0 8px;
        font-size: 20px;
        font-weight: 400;
      }
      main {
        box-sizing: border-box;
        max-width: 1100px;
        margin: 0 auto;
        padding: 16px;
      }
      main > .warning,
      main > .error {
        margin-bottom: 12px;
      }
      .tabs {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-bottom: 16px;
      }
      .tab {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        min-height: 40px;
        padding: 0 16px;
        border: 1px solid var(--divider-color);
        border-radius: 20px;
        background: var(--card-background-color);
        font-size: 15px;
      }
      .tab.on {
        border-color: var(--primary-color);
        box-shadow: inset 0 0 0 1px var(--primary-color);
        color: var(--primary-color);
        font-weight: 500;
      }
      .tab.add {
        border-style: dashed;
        background: transparent;
        color: var(--secondary-text-color);
      }
      .tab ha-icon {
        --mdc-icon-size: 18px;
      }
      .summary {
        display: flex;
        flex-wrap: wrap;
        align-items: flex-start;
        gap: 16px;
        margin-bottom: 16px;
        padding: 16px 20px;
        border: 1px solid var(--divider-color);
        border-radius: var(--ha-card-border-radius, 12px);
        background: var(--card-background-color);
      }
      .about {
        flex: 1;
        min-width: 220px;
      }
      h2 {
        margin: 0 0 6px;
        font-size: 24px;
        font-weight: 400;
        overflow-wrap: anywhere;
      }
      .line {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 14px;
        color: var(--secondary-text-color);
      }
      .line ha-icon {
        --mdc-icon-size: 18px;
      }
      .line.strong {
        margin-top: 4px;
        color: var(--primary-text-color);
      }
      .buttons {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
      }
      .filters {
        display: flex;
        flex-wrap: wrap;
        gap: 12px;
        margin-bottom: 12px;
      }
      .filters input {
        flex: 1;
        min-width: 180px;
        max-width: 360px;
      }
      .segments {
        display: inline-flex;
        border: 1px solid var(--divider-color);
        border-radius: 20px;
        overflow: hidden;
        background: var(--card-background-color);
      }
      .segments button {
        min-height: 40px;
        padding: 0 14px;
        border: none;
        background: transparent;
        font-size: 14px;
      }
      .segments button + button {
        border-left: 1px solid var(--divider-color);
      }
      .segments button.on {
        background: color-mix(in srgb, var(--primary-color) 16%, transparent);
        color: var(--primary-color);
        font-weight: 500;
      }
      .table {
        border: 1px solid var(--divider-color);
        border-radius: var(--ha-card-border-radius, 12px);
        background: var(--card-background-color);
        overflow-x: auto;
      }
      table {
        width: 100%;
        border-collapse: collapse;
        font-size: 14px;
      }
      th,
      td {
        padding: 8px 12px;
        text-align: left;
        vertical-align: middle;
      }
      th {
        padding: 4px;
        border-bottom: 1px solid var(--divider-color);
        font-weight: 500;
        white-space: nowrap;
      }
      th button {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        min-height: 36px;
        padding: 0 8px;
        border: none;
        border-radius: 8px;
        background: transparent;
        color: var(--secondary-text-color);
        font-weight: 500;
        font-size: 13px;
      }
      th.plain {
        padding: 4px 12px;
        color: var(--secondary-text-color);
        font-size: 13px;
      }
      th ha-icon {
        --mdc-icon-size: 16px;
      }
      tbody tr {
        cursor: pointer;
      }
      tbody tr + tr td {
        border-top: 1px solid var(--divider-color);
      }
      tbody tr:hover {
        background: color-mix(in srgb, var(--primary-text-color) 4%, transparent);
      }
      .tick {
        width: 40px;
        padding: 4px 0 4px 8px;
        text-align: center;
      }
      .tick .icon-button {
        color: var(--primary-color);
      }
      .done {
        color: var(--secondary-text-color);
        --mdc-icon-size: 22px;
      }
      .name {
        padding: 0;
        border: none;
        background: transparent;
        font-size: 15px;
        text-align: left;
        overflow-wrap: anywhere;
      }
      .notes {
        max-width: 420px;
        font-size: 13px;
        color: var(--secondary-text-color);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .muted {
        color: var(--secondary-text-color);
      }
      .blank {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 8px;
        padding: 64px 16px;
        text-align: center;
        color: var(--secondary-text-color);
      }
      .blank ha-icon {
        --mdc-icon-size: 56px;
      }
      .blank h2 {
        color: var(--primary-text-color);
      }
      .blank p {
        max-width: 420px;
        margin: 0 0 8px;
      }
      .blank.small {
        padding: 32px 16px;
      }
      .blank .button ha-icon {
        --mdc-icon-size: 18px;
      }
      :host([narrow]) .wide {
        display: none;
      }
      :host([narrow]) main {
        padding: 12px 8px;
      }
      :host([narrow]) .notes {
        max-width: 160px;
      }
    `,
  ];
}

if (!customElements.get("chore-time-panel")) {
  customElements.define("chore-time-panel", ChoreTimePanel);
}
