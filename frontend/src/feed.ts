// One subscription to the backend per Home Assistant connection, shared by
// every card and the panel on the page.

import type { Connection, HomeAssistant, Snapshot } from "./types";

export interface FeedState {
  snapshot?: Snapshot;
  /** Set while the backend cannot be reached, with nothing to show yet. */
  error?: string;
}

type Listener = (state: FeedState) => void;

const RETRY_MS = 5000;

class Feed {
  private listeners = new Set<Listener>();
  private state: FeedState = {};
  private unsubscribe?: () => Promise<void> | void;
  private starting = false;
  private retry?: number;

  constructor(private connection: Connection) {
    // The backend forgets the subscription when the connection drops, for
    // example while Home Assistant restarts.
    connection.addEventListener("ready", () => {
      this.unsubscribe = undefined;
      if (this.listeners.size) void this.start();
    });
  }

  add(listener: Listener): () => void {
    this.listeners.add(listener);
    listener(this.state);
    if (!this.unsubscribe) void this.start();
    return () => {
      this.listeners.delete(listener);
      if (!this.listeners.size) this.stop();
    };
  }

  private publish(state: FeedState): void {
    this.state = state;
    for (const listener of this.listeners) listener(state);
  }

  private async start(): Promise<void> {
    if (this.starting) return;
    this.starting = true;
    window.clearTimeout(this.retry);
    try {
      this.unsubscribe = await this.connection.subscribeMessage<Snapshot>(
        (snapshot) => this.publish({ snapshot }),
        { type: "chore_time/subscribe" },
        // Resubscribing is done above, where a failure can be retried. Right
        // after a restart the integration may not be loaded yet.
        { resubscribe: false },
      );
      if (!this.listeners.size) this.stop();
    } catch (err) {
      if (!this.state.snapshot) this.publish({ error: errorMessage(err) });
      if (this.listeners.size) {
        this.retry = window.setTimeout(() => void this.start(), RETRY_MS);
      }
    } finally {
      this.starting = false;
    }
  }

  private stop(): void {
    window.clearTimeout(this.retry);
    const unsubscribe = this.unsubscribe;
    this.unsubscribe = undefined;
    if (unsubscribe) {
      // Fails harmlessly when the connection is already gone.
      Promise.resolve(unsubscribe()).catch(() => undefined);
    }
  }
}

const feeds = new WeakMap<Connection, Feed>();

/** Follow the backend's state. Returns a function that stops following. */
export function follow(hass: HomeAssistant, listener: Listener): () => void {
  let feed = feeds.get(hass.connection);
  if (!feed) {
    feed = new Feed(hass.connection);
    feeds.set(hass.connection, feed);
  }
  return feed.add(listener);
}

/** Return the readable part of whatever a WebSocket call threw. */
export function errorMessage(err: unknown): string {
  if (err && typeof err === "object" && "message" in err) {
    return String((err as { message: unknown }).message);
  }
  return String(err);
}

/** The version this bundle was loaded as, from its own URL. */
export const LOADED_VERSION = new URL(import.meta.url).searchParams.get("v");

/** Whether the backend now serves a different bundle than the one running. */
export function isOutdated(snapshot: Snapshot | undefined): boolean {
  return Boolean(
    LOADED_VERSION &&
      snapshot?.bundle_version &&
      snapshot.bundle_version !== LOADED_VERSION,
  );
}
