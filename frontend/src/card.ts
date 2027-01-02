// The dashboard card: what is due, with one tap to tick it off.

import { LitElement, css, html, nothing } from "lit";
import type { PropertyValues } from "lit";
import { choreAction } from "./api";
import "./chore-dialog";
import { errorMessage, follow, isOutdated, type FeedState } from "./feed";
import { dueChores, formatWhen, overdueCount, windowStatus } from "./format";
import { controls } from "./styles";
import type { CardConfig, Chore, ChoreList, HomeAssistant } from "./types";

const CARD_TYPE = "chore-time-card";
const DAY_MS = 86_400_000;
const TOAST_MS = 6000;
const UPCOMING_LIMIT = 5;

interface Toast {
  text: string;
  undo?: { listId: string; choreId: string };
  error?: boolean;
}

const LABELS: Record<string, string> = {
  title: "Title",
  lists: "Chore lists",
  show_done: "Show what was just done",
  show_upcoming: "Show what is coming up",
  only_during_chore_time: "Only show chores during chore time",
  allow_manage: "Let administrators add and edit chores here",
};

const HELPERS: Record<string, string> = {
  title: "Leave empty to use the list's name.",
  lists: "Leave empty to show every list.",
  allow_manage: "Turn off for a wall tablet that should only tick chores off.",
};

/** Whether a change of the hass object is one this UI shows. */
export function hassMatters(
  before: HomeAssistant | undefined,
  after: HomeAssistant | undefined,
): boolean {
  return (
    !before ||
    !after ||
    before.connection !== after.connection ||
    before.locale !== after.locale ||
    before.config.time_zone !== after.config.time_zone ||
    before.user?.is_admin !== after.user?.is_admin ||
    before.dockedSidebar !== after.dockedSidebar
  );
}

export class ChoreTimeCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    config: { state: true },
    feed: { state: true },
    dialog: { state: true },
    toast: { state: true },
    pending: { state: true },
  };

  declare hass: HomeAssistant | undefined;
  declare private config: CardConfig;
  declare private feed: FeedState;
  declare private dialog: { listId: string; choreId: string | null } | null;
  declare private toast: Toast | null;
  declare private pending: ReadonlySet<string>;
  private unfollow?: () => void;
  private toastTimer?: number;

  constructor() {
    super();
    this.config = { type: `custom:${CARD_TYPE}` };
    this.feed = {};
    this.dialog = null;
    this.toast = null;
    this.pending = new Set();
  }

  // ----- what Home Assistant asks of a card -----

  setConfig(config: CardConfig): void {
    if (config.lists !== undefined && !Array.isArray(config.lists)) {
      throw new Error("lists must be a list of to-do entities or list names");
    }
    this.config = config;
  }

  getCardSize(): number {
    const rows = this.lists.reduce((sum, list) => sum + 1 + dueChores(list).length, 0);
    return Math.max(2, Math.ceil(rows * 1.1));
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, min_rows: 2 };
  }

  static getStubConfig(): Partial<CardConfig> {
    return { show_upcoming: true };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        {
          name: "lists",
          selector: {
            entity: { multiple: true, filter: { integration: "chore_time", domain: "todo" } },
          },
        },
        { name: "show_upcoming", selector: { boolean: {} } },
        { name: "show_done", selector: { boolean: {} } },
        { name: "only_during_chore_time", selector: { boolean: {} } },
        { name: "allow_manage", default: true, selector: { boolean: {} } },
      ],
      computeLabel: (schema: { name: string }) => LABELS[schema.name],
      computeHelper: (schema: { name: string }) => HELPERS[schema.name],
    };
  }

  // ----- lifecycle -----

  connectedCallback(): void {
    super.connectedCallback();
    this.startFollowing();
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    this.unfollow?.();
    this.unfollow = undefined;
    window.clearTimeout(this.toastTimer);
  }

  protected shouldUpdate(changed: PropertyValues): boolean {
    // Home Assistant hands over a new hass object on every state change in
    // the house. Almost none of them concern this card.
    return (
      changed.size > 1 ||
      !changed.has("hass") ||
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

  // ----- data -----

  private get allLists(): ChoreList[] {
    return this.feed.snapshot?.lists ?? [];
  }

  private find(reference: string): ChoreList | undefined {
    const wanted = reference.trim().toLowerCase();
    return this.allLists.find(
      (list) =>
        list.entity_id === wanted || list.id === reference || list.name.toLowerCase() === wanted,
    );
  }

  private get lists(): ChoreList[] {
    const wanted = this.config.lists;
    if (!wanted?.length) return this.allLists;
    return wanted.flatMap((reference) => this.find(reference) ?? []);
  }

  private get canManage(): boolean {
    return (this.config.allow_manage ?? true) && Boolean(this.hass?.user?.is_admin);
  }

  // ----- actions -----

  private showToast(toast: Toast): void {
    window.clearTimeout(this.toastTimer);
    this.toast = toast;
    this.toastTimer = window.setTimeout(() => {
      this.toast = null;
    }, TOAST_MS);
  }

  private async complete(list: ChoreList, chore: Chore): Promise<void> {
    if (!this.hass || this.pending.has(chore.id)) return;
    this.pending = new Set([...this.pending, chore.id]);
    try {
      await choreAction(this.hass, list.id, chore.id, "complete");
      this.showToast({
        text: `${chore.name} done`,
        undo: { listId: list.id, choreId: chore.id },
      });
    } catch (err) {
      this.showToast({ text: errorMessage(err), error: true });
    } finally {
      const pending = new Set(this.pending);
      pending.delete(chore.id);
      this.pending = pending;
    }
  }

  private async undo(listId: string, choreId: string): Promise<void> {
    if (!this.hass) return;
    this.toast = null;
    try {
      await choreAction(this.hass, listId, choreId, "undo");
    } catch (err) {
      this.showToast({ text: errorMessage(err), error: true });
    }
  }

  private open(list: ChoreList, chore: Chore | null): void {
    this.dialog = { listId: list.id, choreId: chore?.id ?? null };
  }

  // ----- rendering -----

  protected render() {
    if (!this.hass) return nothing;
    const snapshot = this.feed.snapshot;
    const lists = this.lists;
    const title = this.config.title?.trim();
    const missing = (this.config.lists ?? []).filter((reference) => !this.find(reference));

    let body;
    if (!snapshot) {
      body = html`<div class="message">
        ${this.feed.error ? "Chore Time is not available." : "Loading…"}
      </div>`;
    } else if (!snapshot.loaded) {
      body = html`<div class="message">Chore Time is not running.</div>`;
    } else if (!this.allLists.length) {
      body = html`<div class="message">
        No chore lists yet. Create one in the Chores panel in the sidebar.
      </div>`;
    } else {
      body = html`
        ${missing.map(
          (reference) => html`<div class="warning">No chore list matches "${reference}".</div>`,
        )}
        ${lists.map((list) =>
          this.renderList(list, lists.length === 1 && title ? title : list.name),
        )}
      `;
    }

    const dialogList = this.allLists.find((list) => list.id === this.dialog?.listId);
    return html`
      <ha-card>
        ${isOutdated(snapshot)
          ? html`<div class="warning">
              Chore Time was updated.
              <button class="button" @click=${() => location.reload()}>Reload</button>
            </div>`
          : nothing}
        ${title && lists.length !== 1 ? html`<h2 class="card-title">${title}</h2>` : nothing}
        ${body}
        ${this.toast
          ? html`<div class="toast ${this.toast.error ? "failed" : ""}" role="status">
              <span>${this.toast.text}</span>
              ${this.toast.undo
                ? html`<button
                    class="button"
                    @click=${() => {
                      const undo = this.toast?.undo;
                      if (undo) void this.undo(undo.listId, undo.choreId);
                    }}
                  >
                    Undo
                  </button>`
                : nothing}
            </div>`
          : nothing}
      </ha-card>
      <chore-time-chore-dialog
        .hass=${this.hass}
        .list=${dialogList}
        .choreId=${this.dialog?.choreId ?? null}
        .open=${Boolean(this.dialog && dialogList)}
        .canManage=${this.canManage}
        @closed=${() => {
          this.dialog = null;
        }}
      ></chore-time-chore-dialog>
    `;
  }

  private renderList(list: ChoreList, heading: string) {
    const hass = this.hass!;
    const due = dueChores(list);
    const overdue = overdueCount(list);
    const status = windowStatus(hass, list);
    const waiting =
      Boolean(this.config.only_during_chore_time) &&
      list.window_source !== "none" &&
      !list.chore_time;
    const done = this.config.show_done && !waiting ? this.recentlyDone(list) : [];
    const upcoming =
      this.config.show_upcoming && !waiting
        ? list.chores
            .filter((chore) => chore.status !== "due" && chore.next_due && !done.includes(chore))
            .sort((a, b) => a.next_due!.localeCompare(b.next_due!))
            .slice(0, UPCOMING_LIMIT)
        : [];

    return html`
      <section>
        <div class="head">
          <div class="titles">
            <h3>${heading}</h3>
            ${status || overdue
              ? html`<div class="status">
                  ${status}
                  ${overdue && !waiting
                    ? html`<span class="badge overdue">${overdue} overdue</span>`
                    : nothing}
                </div>`
              : nothing}
          </div>
          ${this.canManage
            ? html`<button
                class="icon-button"
                aria-label="Add a chore to ${list.name}"
                title="Add chore"
                @click=${() => this.open(list, null)}
              >
                <ha-icon icon="mdi:plus"></ha-icon>
              </button>`
            : nothing}
        </div>
        ${list.source_ok
          ? nothing
          : html`<div class="warning">
              <ha-icon icon="mdi:calendar-alert"></ha-icon>
              The calendar for this list can't be read.
            </div>`}
        ${waiting
          ? nothing
          : due.length
            ? html`<ul>
                ${due.map((chore) => this.renderDue(list, chore))}
              </ul>`
            : html`<div class="empty">
                <ha-icon icon="mdi:check-circle-outline"></ha-icon>
                ${list.chores.length ? "Nothing to do" : "No chores in this list yet"}
              </div>`}
        ${done.length
          ? html`<h4>Done</h4>
              <ul>
                ${done.map((chore) => this.renderOther(list, chore, "mdi:check-circle"))}
              </ul>`
          : nothing}
        ${upcoming.length
          ? html`<h4>Coming up</h4>
              <ul>
                ${upcoming.map((chore) => this.renderOther(list, chore, "mdi:clock-outline"))}
              </ul>`
          : nothing}
      </section>
    `;
  }

  private recentlyDone(list: ChoreList): Chore[] {
    const since = Math.min(
      Date.now() - DAY_MS,
      list.chore_time ? Date.parse(list.chore_time.start) : Infinity,
    );
    return list.chores
      .filter(
        (chore) =>
          chore.status === "done" &&
          chore.last_completed &&
          Date.parse(chore.last_completed) >= since,
      )
      .sort((a, b) => b.last_completed!.localeCompare(a.last_completed!));
  }

  private renderDue(list: ChoreList, chore: Chore) {
    const busy = this.pending.has(chore.id);
    return html`
      <li class="row">
        <button
          class="main"
          ?disabled=${busy}
          aria-label="Mark ${chore.name} done"
          @click=${() => this.complete(list, chore)}
        >
          <ha-icon
            class="check"
            icon=${busy ? "mdi:progress-check" : "mdi:checkbox-blank-circle-outline"}
          ></ha-icon>
          <span class="text">
            <span class="name">${chore.name}</span>
            ${chore.notes ? html`<span class="secondary">${chore.notes}</span>` : nothing}
          </span>
          ${chore.overdue
            ? html`<span class="badge overdue">
                ${chore.missed > 1 ? `Missed ${chore.missed}` : "Overdue"}
              </span>`
            : nothing}
        </button>
        <button
          class="icon-button"
          aria-label="More about ${chore.name}"
          @click=${() => this.open(list, chore)}
        >
          <ha-icon icon="mdi:dots-vertical"></ha-icon>
        </button>
      </li>
    `;
  }

  private renderOther(list: ChoreList, chore: Chore, icon: string) {
    return html`
      <li class="row quiet">
        <button class="main" @click=${() => this.open(list, chore)}>
          <ha-icon class="check" icon=${icon}></ha-icon>
          <span class="text"><span class="name">${chore.name}</span></span>
          ${chore.next_due
            ? html`<span class="when">${formatWhen(this.hass!, chore.next_due)}</span>`
            : nothing}
        </button>
      </li>
    `;
  }

  static styles = [
    controls,
    css`
      :host {
        display: block;
      }
      ha-card {
        padding: 8px 0 12px;
        overflow: hidden;
      }
      .card-title {
        margin: 0;
        padding: 12px 16px 0;
        font-size: var(--ha-card-header-font-size, 24px);
        font-weight: 400;
      }
      section + section {
        margin-top: 8px;
        padding-top: 8px;
        border-top: 1px solid var(--divider-color);
      }
      .head {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 8px 8px 4px 16px;
        min-height: 40px;
      }
      .titles {
        flex: 1;
        min-width: 0;
      }
      h3 {
        margin: 0;
        font-size: 18px;
        font-weight: 500;
        overflow-wrap: anywhere;
      }
      .status {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 4px 8px;
        margin-top: 2px;
        font-size: 14px;
        color: var(--secondary-text-color);
      }
      h4 {
        margin: 12px 16px 2px;
        font-size: 12px;
        font-weight: 500;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: var(--secondary-text-color);
      }
      ul {
        margin: 0;
        padding: 0;
        list-style: none;
      }
      .row {
        display: flex;
        align-items: center;
        padding-right: 8px;
      }
      .main {
        display: flex;
        align-items: center;
        flex: 1;
        gap: 14px;
        min-width: 0;
        min-height: 52px;
        padding: 6px 8px 6px 16px;
        border: none;
        background: transparent;
        text-align: left;
      }
      .main:hover:not(:disabled) {
        background: color-mix(in srgb, var(--primary-text-color) 5%, transparent);
      }
      .check {
        flex: none;
        color: var(--primary-color);
        --mdc-icon-size: 28px;
      }
      .text {
        display: flex;
        flex-direction: column;
        flex: 1;
        min-width: 0;
      }
      .name {
        font-size: 16px;
        overflow-wrap: anywhere;
      }
      .secondary {
        font-size: 13px;
        color: var(--secondary-text-color);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .quiet .main {
        min-height: 40px;
        padding-right: 16px;
      }
      .quiet .check {
        color: var(--secondary-text-color);
        --mdc-icon-size: 22px;
      }
      .quiet .name {
        font-size: 15px;
      }
      .quiet {
        padding-right: 0;
      }
      .when {
        flex: none;
        font-size: 14px;
        color: var(--secondary-text-color);
      }
      .empty,
      .message {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 12px 16px;
        color: var(--secondary-text-color);
      }
      .empty ha-icon {
        color: var(--success-color, var(--primary-color));
      }
      .warning {
        margin: 4px 16px 8px;
      }
      /* In the flow of the card, so that it never covers a chore. It takes
         the room of the row that was just ticked off. */
      .toast {
        display: flex;
        margin: 8px 8px 0;
        align-items: center;
        gap: 12px;
        padding: 6px 8px 6px 16px;
        min-height: 40px;
        border-radius: 12px;
        background: var(--primary-text-color);
        color: var(--card-background-color, #fff);
        font-size: 14px;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
      }
      .toast span {
        flex: 1;
        overflow-wrap: anywhere;
      }
      .toast .button {
        border: none;
        color: inherit;
        font-weight: 600;
      }
      .toast.failed {
        background: var(--error-color);
        color: #fff;
      }
    `,
  ];
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, ChoreTimeCard);
}

interface CustomCardEntry {
  type: string;
  name: string;
  description: string;
  preview: boolean;
  documentationURL: string;
  getEntitySuggestion?: (hass: HomeAssistant, entityId: string) => { config: CardConfig } | null;
}

const cards = ((window as unknown as { customCards?: CustomCardEntry[] }).customCards ??= []);
if (!cards.some((card) => card.type === CARD_TYPE)) {
  cards.push({
    type: CARD_TYPE,
    name: "Chore Time",
    description: "The chores that are due, with one tap to tick them off.",
    preview: true,
    documentationURL: "https://github.com/sneelco/hass-chore-time",
    getEntitySuggestion: (hass, entityId) =>
      entityId.startsWith("todo.") && hass.entities?.[entityId]?.platform === "chore_time"
        ? { config: { type: `custom:${CARD_TYPE}`, lists: [entityId] } }
        : null,
  });
}
