// A modal dialog built on the browser's own <dialog>. Home Assistant's dialog
// components are internal and change between releases, so they are not used.

import { LitElement, css, html } from "lit";
import { controls } from "./styles";

export class ChoreTimeDialog extends LitElement {
  static properties = {
    open: { type: Boolean },
    heading: {},
  };

  declare open: boolean;
  declare heading: string;

  constructor() {
    super();
    this.open = false;
    this.heading = "";
  }

  private get dialog(): HTMLDialogElement | null {
    return this.renderRoot.querySelector("dialog");
  }

  protected updated(): void {
    const dialog = this.dialog;
    if (!dialog) return;
    if (this.open && !dialog.open) dialog.showModal();
    else if (!this.open && dialog.open) dialog.close();
  }

  private requestClose(): void {
    this.dispatchEvent(new CustomEvent("closed"));
  }

  private onCancel(event: Event): void {
    // Escape. The owner decides whether the dialog really closes.
    event.preventDefault();
    this.requestClose();
  }

  private onClick(event: MouseEvent): void {
    // A click on the backdrop lands on the <dialog> element itself.
    if (event.target === this.dialog) this.requestClose();
  }

  protected render() {
    return html`
      <dialog @cancel=${this.onCancel} @click=${this.onClick}>
        <div class="surface">
          <header>
            <h2>${this.heading}</h2>
            <button class="icon-button" aria-label="Close" @click=${this.requestClose}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </header>
          <div class="content"><slot></slot></div>
          <footer><slot name="actions"></slot></footer>
        </div>
      </dialog>
    `;
  }

  static styles = [
    controls,
    css`
      dialog {
        width: min(520px, calc(100vw - 24px));
        max-height: calc(100dvh - 24px);
        padding: 0;
        border: none;
        border-radius: var(--ha-dialog-border-radius, 24px);
        background: var(--ha-dialog-surface-background, var(--card-background-color, #fff));
        color: var(--primary-text-color);
        box-shadow: 0 8px 40px rgba(0, 0, 0, 0.3);
        overflow: hidden;
      }
      dialog::backdrop {
        background: rgba(0, 0, 0, 0.5);
      }
      .surface {
        display: flex;
        flex-direction: column;
        max-height: calc(100dvh - 24px);
      }
      header {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 12px 12px 4px 24px;
      }
      h2 {
        flex: 1;
        margin: 0;
        font-size: 20px;
        font-weight: 500;
        overflow-wrap: anywhere;
      }
      .content {
        flex: 1;
        overflow-y: auto;
        padding: 8px 24px 16px;
      }
      footer {
        display: flex;
        flex-wrap: wrap;
        justify-content: flex-end;
        gap: 8px;
        padding: 8px 16px 16px;
      }
    `,
  ];
}

if (!customElements.get("chore-time-dialog")) {
  customElements.define("chore-time-dialog", ChoreTimeDialog);
}
